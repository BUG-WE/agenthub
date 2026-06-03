"""PM-in-the-loop scheduler for TaskPlan execution."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from .compat import parse_verdict_json
from .executor import StatusCallback, TaskGraphExecutor, TaskResult
from .flags import MAX_ROUNDS
from .schema import TaskPlan, Verdict
from .validator import validate_verdict


ReviewCallback = Callable[[str, dict[str, TaskResult], int], Verdict | None | Awaitable[Verdict | None]]


def build_plan_analysis_note(plan: TaskPlan) -> str:
    """Build a user-facing PM note that explains the scheduling choice."""
    goal = _clip(plan.goal, 180)
    if len(plan.tasks) == 1:
        task = plan.tasks[0]
        return (
            f"PM 分析：目标是「{goal}」。这次不需要拆成多路任务，"
            f"直接由 {task.assignee} 处理「{_clip(task.title, 120)}」。"
            f"交付标准：{_clip(task.done_when, 160)}"
        )

    lines = [
        f"PM 分析：目标是「{goal}」。这次需要 {len(plan.tasks)} 个任务协作，我会按依赖关系推进："
    ]
    for task in plan.tasks:
        dependency = f"；依赖 {', '.join(task.depends_on)}" if task.depends_on else ""
        lines.append(f"- {task.id} · {task.assignee}：{_clip(task.title, 120)}{dependency}")
    return "\n".join(lines)


def build_final_summary_note(plan: TaskPlan, results: dict[str, TaskResult]) -> str:
    """Build the closing PM note from task statuses and concise outputs."""
    ordered_results = _ordered_results(plan, results)
    if not ordered_results:
        return f"PM 总结：目标「{_clip(plan.goal, 180)}」尚未产生任务结果。"

    counts = {"ok": 0, "failed": 0, "blocked": 0}
    for result in ordered_results:
        status = str(getattr(result.status, "value", result.status))
        if status in counts:
            counts[status] += 1

    if counts["failed"] or counts["blocked"]:
        headline = "还有未完成项"
    else:
        headline = "已完成"
    lines = [
        (
            f"PM 总结：目标「{_clip(plan.goal, 180)}」{headline}。"
            f"任务结果：完成 {counts['ok']} / 失败 {counts['failed']} / 受阻 {counts['blocked']}。"
        )
    ]
    for result in ordered_results:
        status = str(getattr(result.status, "value", result.status))
        label = _status_label(status)
        lines.append(f"- {result.task_id} [{label}] {result.assignee}：{_result_brief(result)}")
    return "\n".join(lines)


class PMScheduler:
    def __init__(
        self,
        *,
        dispatcher,
        session,
        session_factory,
        available_agents: set[str],
        history: list[dict[str, Any]] | None = None,
        executor: TaskGraphExecutor | None = None,
        reviewer: ReviewCallback | None = None,
        status_callback: StatusCallback | None = None,
        max_rounds: int = MAX_ROUNDS,
    ) -> None:
        self.dispatcher = dispatcher
        self.session = session
        self.session_factory = session_factory
        self.available_agents = set(available_agents)
        self.history = list(history or [])
        self.executor = executor
        self.reviewer = reviewer
        self.status_callback = status_callback
        self.max_rounds = max_rounds

    async def run(self, plan: TaskPlan) -> dict[str, TaskResult]:
        executor = self.executor or TaskGraphExecutor(
            self.dispatcher,
            self.session,
            self.session_factory,
            plan.goal,
            self.history,
            status_callback=self.status_callback,
        )
        round_no = 0
        all_results: dict[str, TaskResult] = {}
        pending = list(plan.tasks)

        while True:
            round_no += 1
            if round_no > self.max_rounds:
                await self._note(f"Reached maximum PM rounds ({self.max_rounds}); submitting current results.")
                break

            if hasattr(executor, "run_once_with_context"):
                results = await executor.run_once_with_context(pending, all_results)
            else:
                results = await executor.run_once(pending)
            all_results.update(results)

            verdict = await self._ask_pm_review(plan, all_results, round_no)
            if verdict is None or verdict.verdict == "done":
                break

            try:
                validate_verdict(verdict, self.available_agents, existing_task_ids=set(all_results))
            except Exception:
                break
            await self._note(f"PM requested rework after round {round_no}: {len(verdict.tasks)} task(s).")
            pending = list(verdict.tasks)

        await self._note(build_final_summary_note(plan, all_results))
        return all_results

    async def _ask_pm_review(self, plan: TaskPlan, results: dict[str, TaskResult], round_no: int) -> Verdict | None:
        if self.reviewer is not None:
            verdict = self.reviewer(plan.goal, results, round_no)
            if inspect.isawaitable(verdict):
                verdict = await verdict
            return verdict

        prompt = build_review_prompt_messages(plan, results, round_no, self.history, self.available_agents)
        try:
            async with self.session_factory() as db_session:
                agent_override = {"name": "Orchestrator", "provider": "vllm"}
                if hasattr(self.dispatcher, "_resolve_agent"):
                    agent = await self.dispatcher._resolve_agent(db_session, "Orchestrator")
                    agent_override = agent or agent_override
                agent_override = _agent_with_system_prompt(agent_override, _review_system_prompt(self.available_agents))
                agent_override = _agent_with_guided_json(agent_override, Verdict.model_json_schema())
                reply = await self.dispatcher._collect_agent_reply(
                    model_name="Orchestrator",
                    history=prompt,
                    user_content="",
                    db_session=db_session,
                    agent_override=agent_override,
                )
                await _finalize_session(db_session)
            return parse_verdict_json(reply.content)
        except Exception:
            return None

    async def _note(self, content: str) -> None:
        async with self.session_factory() as db_session:
            await self.dispatcher.broadcast_note(self.session, db_session, content)
            await _finalize_session(db_session)


def build_review_prompt_messages(
    plan_or_goal: TaskPlan | str,
    results: dict[str, TaskResult],
    round_no: int,
    history: list[dict[str, Any]] | None = None,
    available_agents: set[str] | None = None,
) -> list[dict[str, Any]]:
    if isinstance(plan_or_goal, TaskPlan):
        goal = plan_or_goal.goal
        plan_lines = [
            "TaskPlan:",
            f"- strategy: {plan_or_goal.strategy.value}",
            f"- tasks: {plan_or_goal.model_dump_json()}",
        ]
    else:
        goal = plan_or_goal
        plan_lines = []

    history_lines = []
    if history:
        history_lines.append("Conversation history summary:")
        for message in history[-12:]:
            sender = str(message.get("sender") or message.get("role") or "unknown")
            content = str(message.get("content") or "").replace("\n", " ").strip()
            if content:
                history_lines.append(f"- {sender}: {content[:500]}")

    lines = [
        f"PM review round {round_no}.",
        f"Goal: {goal}",
        f"Current group members available for rework tasks: {', '.join(sorted(available_agents or set())) or '(none)'}",
        "If you return rework tasks, every assignee must exactly match one of the current group members above.",
        *plan_lines,
        *history_lines,
        "Task statuses and outputs:",
    ]
    for task_id, result in results.items():
        status = result.status.value
        if result.error:
            body = f"error={result.error}"
        else:
            body = result.content or "(no content)"
        lines.append(f"- {task_id} [{status}] from {result.assignee}: {body}")
    lines.append('Return only Verdict JSON: {"verdict":"done"|"rework","tasks":[...]}')
    return [
        {
            "role": "system",
            "content": _review_system_prompt(available_agents or set()),
            "sender": "AgentHub",
        },
        {
            "role": "user",
            "content": "\n".join(lines),
            "sender": "AgentHub",
        },
    ]


def _review_system_prompt(available_agents: set[str]) -> str:
    names = ", ".join(sorted(available_agents)) or "(none)"
    return (
        "You are the PM reviewing task execution. Output only one valid Verdict JSON object. "
        "No markdown fences and no text outside JSON. "
        f"Current group members available as assignees: {names}. "
        "Never assign rework to an agent that is not in this group."
    )


def _ordered_results(plan: TaskPlan, results: dict[str, TaskResult]) -> list[TaskResult]:
    ordered: list[TaskResult] = []
    seen: set[str] = set()
    for task in plan.tasks:
        result = results.get(task.id)
        if result is None:
            continue
        ordered.append(result)
        seen.add(task.id)
    for task_id, result in results.items():
        if task_id not in seen:
            ordered.append(result)
    return ordered


def _status_label(status: str) -> str:
    return {
        "ok": "完成",
        "failed": "失败",
        "blocked": "受阻",
        "running": "进行中",
    }.get(status, status)


def _result_brief(result: TaskResult) -> str:
    if result.error:
        return _clip(f"错误：{result.error}", 180)

    parts: list[str] = []
    body = " ".join(str(result.content or "").split())
    if body:
        parts.append(_clip(body, 180))

    artifact = result.artifact if isinstance(result.artifact, dict) else None
    if artifact:
        title = artifact.get("title") or artifact.get("filename") or artifact.get("type") or "产物"
        parts.append(f"产物：{_clip(str(title), 80)}")

    deployment = result.deployment if isinstance(result.deployment, dict) else None
    if deployment:
        status = deployment.get("status") or "ready"
        url = deployment.get("url")
        deployment_text = f"部署：{status}"
        if url:
            deployment_text += f" {url}"
        parts.append(_clip(deployment_text, 120))

    return "；".join(parts) if parts else "无文本产出"


def _clip(value: str, limit: int) -> str:
    text = str(value or "").replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}..."


def _agent_with_system_prompt(agent: Any, system_prompt: str) -> Any:
    if agent is None:
        return None
    if isinstance(agent, dict):
        next_agent = dict(agent)
        next_agent["system_prompt"] = system_prompt
        return next_agent
    return {
        "name": getattr(agent, "name"),
        "avatar": getattr(agent, "avatar", ""),
        "description": getattr(agent, "description", ""),
        "tags": getattr(agent, "tags", None),
        "provider": getattr(agent, "provider", "vllm"),
        "model": getattr(agent, "model", ""),
        "system_prompt": system_prompt,
        "enabled": getattr(agent, "enabled", True),
        "group_chain": getattr(agent, "group_chain", False),
        "api_base": getattr(agent, "api_base", ""),
        "api_key": getattr(agent, "api_key", ""),
        "custom": getattr(agent, "custom", False),
    }


def _agent_with_guided_json(agent: Any, schema: dict[str, Any]) -> Any:
    if agent is None:
        return None
    if isinstance(agent, dict):
        next_agent = dict(agent)
        next_agent["guided_json"] = schema
        return next_agent
    return {
        "name": getattr(agent, "name"),
        "avatar": getattr(agent, "avatar", ""),
        "description": getattr(agent, "description", ""),
        "tags": getattr(agent, "tags", None),
        "provider": getattr(agent, "provider", "vllm"),
        "model": getattr(agent, "model", ""),
        "system_prompt": getattr(agent, "system_prompt", ""),
        "enabled": getattr(agent, "enabled", True),
        "group_chain": getattr(agent, "group_chain", False),
        "api_base": getattr(agent, "api_base", ""),
        "api_key": getattr(agent, "api_key", ""),
        "custom": getattr(agent, "custom", False),
        "guided_json": schema,
    }


async def _finalize_session(db_session: Any) -> None:
    if hasattr(db_session, "commit"):
        await db_session.commit()
    else:
        await db_session.flush()

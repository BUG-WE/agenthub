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

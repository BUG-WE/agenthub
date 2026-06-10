"""PM-in-the-loop scheduler for TaskPlan execution."""

from __future__ import annotations

import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .compat import parse_verdict_json
from .executor import StatusCallback, TaskGraphExecutor, TaskResult
from .flags import MAX_ROUNDS
from .schema import TaskPlan, Verdict
from .validator import validate_verdict


ReviewCallback = Callable[[str, dict[str, TaskResult], int], Verdict | None | Awaitable[Verdict | None]]


def build_plan_analysis_note(plan: TaskPlan) -> tuple[str, dict]:
    """Build the opening PM note + structured meta for frontend consumers.

    Returns ``(content, meta)``. ``content`` stays a readable fallback for
    legacy consumers / tests / text exports; ``meta`` carries the same
    information in a UI-friendly shape (subtype=plan_analysis). The chat
    stream still renders this opening note as Markdown, while side panels
    and future UI affordances can read the task rows from ``meta``.
    """
    goal = _clip(plan.goal, 180)
    tasks_meta = [
        {
            "id": task.id,
            "assignee": task.assignee,
            "title": _clip(task.title, 120),
            "depends_on": list(task.depends_on or []),
            "done_when": _clip(task.done_when, 200),
        }
        for task in plan.tasks
    ]
    meta = {
        "subtype": "plan_analysis",
        "goal": goal,
        "tasks": tasks_meta,
        "single": len(plan.tasks) == 1,
    }

    if len(plan.tasks) == 1:
        task = plan.tasks[0]
        content = (
            f"PM 分析：目标是「{goal}」。这次不需要拆成多路任务，"
            f"直接由 {task.assignee} 处理「{_clip(task.title, 120)}」。"
            f"交付标准：{_clip(task.done_when, 160)}"
        )
        return content, meta

    lines = [
        f"PM 分析：目标是「{goal}」。这次需要 {len(plan.tasks)} 个任务协作，我会按依赖关系推进："
    ]
    for task in plan.tasks:
        dependency = f"；依赖 {', '.join(task.depends_on)}" if task.depends_on else ""
        lines.append(f"- {task.id} · {task.assignee}：{_clip(task.title, 120)}{dependency}")
    return "\n".join(lines), meta


def build_final_summary_note(
    plan: TaskPlan,
    results: dict[str, TaskResult],
    *,
    duration_ms: int | None = None,
) -> tuple[str, dict]:
    """Build the closing PM note + meta for the summary card.

    Returns ``(content, meta)``. Meta carries the per-task status, brief,
    and overall counts so the frontend can render a progress bar + a
    color-coded result list. Content remains plain text for fallback.
    """
    ordered_results = _ordered_results(plan, results)
    goal = _clip(plan.goal, 180)

    if not ordered_results:
        meta_empty = {
            "subtype": "summary",
            "goal": goal,
            "counts": {"ok": 0, "failed": 0, "blocked": 0},
            "total_tasks": len(plan.tasks),
            "pending_count": len(plan.tasks),
            "completion_rate": 0,
            "duration_ms": duration_ms,
            "artifact_count": 0,
            "deployment_count": 0,
            "artifact_additions": 0,
            "artifact_deletions": 0,
            "artifacts": [],
            "headline": "尚未产生任务结果",
        }
        return f"PM 总结：目标「{goal}」尚未产生任务结果。", meta_empty

    counts = {"ok": 0, "failed": 0, "blocked": 0}
    for result in ordered_results:
        status = str(getattr(result.status, "value", result.status))
        if status in counts:
            counts[status] += 1

    if counts["failed"] or counts["blocked"]:
        headline = "还有未完成项"
    else:
        headline = "已完成"

    total_tasks = max(len(plan.tasks), len(ordered_results))
    finished_tasks = counts["ok"] + counts["failed"] + counts["blocked"]
    pending_count = max(total_tasks - finished_tasks, 0)
    completion_rate = round((counts["ok"] / total_tasks) * 100) if total_tasks else 0
    artifact_changes = _collect_artifact_changes(ordered_results)
    artifact_count = len(artifact_changes)
    artifact_additions = sum(item["additions"] for item in artifact_changes)
    artifact_deletions = sum(item["deletions"] for item in artifact_changes)
    deployment_count = sum(1 for result in ordered_results if result.deployment)

    lines = [
        (
            f"PM 总结：目标「{goal}」{headline}。"
            f"任务结果：完成 {counts['ok']} / 失败 {counts['failed']} / 受阻 {counts['blocked']}。"
        )
    ]

    meta = {
        "subtype": "summary",
        "goal": goal,
        "counts": counts,
        "total_tasks": total_tasks,
        "pending_count": pending_count,
        "completion_rate": completion_rate,
        "duration_ms": duration_ms,
        "artifact_count": artifact_count,
        "deployment_count": deployment_count,
        "artifact_additions": artifact_additions,
        "artifact_deletions": artifact_deletions,
        "artifacts": artifact_changes,
        "headline": headline,
    }
    return "\n".join(lines), meta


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
        started_at = time.perf_counter()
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
                await self._note(
                    f"Reached maximum PM rounds ({self.max_rounds}); submitting current results.",
                    subtype="cutoff",
                    meta={"max_rounds": self.max_rounds},
                )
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
            await self._note(
                f"PM requested rework after round {round_no}: {len(verdict.tasks)} task(s).",
                subtype="rework",
                meta={
                    "round_no": round_no,
                    "task_ids": [t.id for t in verdict.tasks],
                },
            )
            pending = list(verdict.tasks)

        duration_ms = max(0, round((time.perf_counter() - started_at) * 1000))
        summary_content, summary_meta = build_final_summary_note(plan, all_results, duration_ms=duration_ms)
        await self._note(summary_content, subtype=summary_meta["subtype"], meta=summary_meta)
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

    async def _note(
        self,
        content: str,
        *,
        subtype: str | None = None,
        meta: dict | None = None,
    ) -> None:
        async with self.session_factory() as db_session:
            await self.dispatcher.broadcast_note(
                self.session,
                db_session,
                content,
                subtype=subtype,
                meta=meta,
            )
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
        pinned_history = [message for message in history if message.get("pinned")]
        rolling_history = [message for message in history if not message.get("pinned")]

        if pinned_history:
            history_lines.append("Pinned long-term context anchors:")
        for message in pinned_history[-12:]:
            sender = str(message.get("sender") or message.get("role") or "unknown")
            content = str(message.get("content") or "").replace("\n", " ").strip()
            if content:
                history_lines.append(f"- {sender}: {content[:500]}")

        if rolling_history:
            history_lines.append("Recent conversation history summary:")
        for message in rolling_history[-12:]:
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


def _collect_artifact_changes(results: list[TaskResult]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for result in results:
        for artifact in _artifact_items(result.artifact):
            body = _artifact_body(artifact)
            stats = _artifact_stats(artifact, body)
            filename = _artifact_filename(artifact, len(changes) + 1)
            item_id = str(artifact.get("id") or f"{result.task_id}:{filename}:{len(changes)}")
            if item_id in seen:
                continue
            seen.add(item_id)
            changes.append(
                {
                    "id": item_id,
                    "task_id": result.task_id,
                    "assignee": result.assignee,
                    "status": str(getattr(result.status, "value", result.status)),
                    "type": str(artifact.get("type") or "file"),
                    "title": _clip(str(artifact.get("title") or filename), 120),
                    "filename": filename,
                    "language": str(artifact.get("language") or ""),
                    "mimeType": artifact.get("mimeType"),
                    "change_type": str(artifact.get("changeType") or artifact.get("change_type") or _default_change_type(artifact)),
                    "additions": stats["additions"],
                    "deletions": stats["deletions"],
                    "content": body,
                    "code": body,
                    "size_bytes": _optional_int(artifact.get("sizeBytes") or artifact.get("size_bytes")),
                }
            )
    return changes


def _artifact_items(container: Any) -> list[dict[str, Any]]:
    if not isinstance(container, dict):
        return []
    if container.get("type") == "collection" and isinstance(container.get("items"), list):
        return [item for item in container["items"] if isinstance(item, dict)]
    return [container]


def _artifact_body(artifact: dict[str, Any]) -> str:
    return str(artifact.get("code") if artifact.get("code") is not None else artifact.get("content") or "")


def _artifact_filename(artifact: dict[str, Any], index: int) -> str:
    filename = str(artifact.get("filename") or artifact.get("path") or "").strip()
    if filename:
        return filename
    artifact_type = str(artifact.get("type") or "file").strip().lower()
    extension = {"code": "txt", "diff": "diff", "html": "html"}.get(artifact_type, "file")
    return f"artifact-{index}.{extension}"


def _artifact_stats(artifact: dict[str, Any], body: str) -> dict[str, int]:
    additions = _optional_int(artifact.get("additions"))
    deletions = _optional_int(artifact.get("deletions"))
    stats = artifact.get("stats")
    if isinstance(stats, dict):
        additions = additions if additions is not None else _optional_int(stats.get("additions"))
        deletions = deletions if deletions is not None else _optional_int(stats.get("deletions"))
    if additions is not None or deletions is not None:
        return {"additions": max(additions or 0, 0), "deletions": max(deletions or 0, 0)}

    if str(artifact.get("type") or "").lower() == "diff":
        return _diff_line_stats(body)
    if str(artifact.get("encoding") or "").lower() == "base64":
        return {"additions": 0, "deletions": 0}
    return {"additions": len((body or "").splitlines()), "deletions": 0}


def _diff_line_stats(diff_text: str) -> dict[str, int]:
    additions = 0
    deletions = 0
    for line in (diff_text or "").splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return {"additions": additions, "deletions": deletions}


def _default_change_type(artifact: dict[str, Any]) -> str:
    return "modified" if str(artifact.get("type") or "").lower() == "diff" else "created"


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _status_label(status: str) -> str:
    return {
        "ok": "完成",
        "failed": "失败",
        "blocked": "受阻",
        "running": "进行中",
    }.get(status, status)


def _result_brief(result: TaskResult) -> str:
    """One-line label for the summary card / fallback text.

    Intentionally short — the worker's full output already appears in its
    own agent bubble above the summary, so the card should only carry
    quick-glance labels (artifact name, deployment status, error). Older
    revisions dumped the first 180 chars of the body here, which produced
    near-duplicate text right under the very bubble the user just read.
    """
    if result.error:
        return _clip(f"错误：{result.error}", 180)

    parts: list[str] = []

    artifact = result.artifact if isinstance(result.artifact, dict) else None
    if artifact:
        if artifact.get("type") == "collection" and isinstance(artifact.get("items"), list):
            parts.append(f"产物 ×{len(artifact['items'])}")
        else:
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

    if parts:
        return "；".join(parts)

    # Pure-text reply (no artifact, no deployment): just say "已交付"
    # rather than echoing the body — full text is in the bubble above.
    body = " ".join(str(result.content or "").split())
    return "已交付" if body else "无输出"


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
        "command_path": getattr(agent, "command_path", ""),
        "working_dir": getattr(agent, "working_dir", ""),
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
        "command_path": getattr(agent, "command_path", ""),
        "working_dir": getattr(agent, "working_dir", ""),
        "custom": getattr(agent, "custom", False),
        "guided_json": schema,
    }


async def _finalize_session(db_session: Any) -> None:
    if hasattr(db_session, "commit"):
        await db_session.commit()
    else:
        await db_session.flush()

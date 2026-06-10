"""Single-round DAG executor for PM scheduler tasks."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from collections import defaultdict, deque
from dataclasses import dataclass
from enum import Enum
from typing import Any

from ..artifacts import content_with_artifact_context
from .schema import Task


EMPTY_REPLY_MESSAGE = "Agent returned no content or artifact."
EMPTY_PROVIDER_RESPONSE_ERROR = "Provider returned an empty response with no visible content, artifact, or deployment."
EMPTY_REPLY_RETRY_PROMPT = (
    "Your previous response for this subtask was empty. "
    "Return the completed subtask result directly now. "
    "If the subtask asks for an outline, checklist, summary, or prose, answer in plain text. "
    "If it asks for a deliverable file, include an AgentHub artifact."
)


class PMRuntimeError(Exception):
    """Raised when the task graph cannot be executed."""


class TaskStatus(str, Enum):
    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass(slots=True)
class TaskResult:
    task_id: str
    assignee: str
    status: TaskStatus
    content: str
    artifact: dict | None
    deployment: dict | None
    error: str | None = None


StatusCallback = Callable[[Task, TaskStatus, str | None], Awaitable[None] | None]


def build_worker_prompt(
    task: Task,
    goal: str,
    dep_results: dict[str, TaskResult],
    conversation_context: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "You are being assigned one focused subtask by a project manager. "
                "Complete only this subtask using the provided inputs. "
                "If the current task refers to prior work with phrases like this, it, previous result, "
                "previous round, just now, or their non-English equivalents, or asks for a document/summary "
                "without restating the subject, resolve that reference from the conversation context below."
            ),
            "sender": "AgentHub",
        },
        {
            "role": "user",
            "content": f"[Goal] {goal}\n[Your task] {task.title}\n[Done when] {task.done_when}",
            "sender": "AgentHub",
        },
    ]
    if conversation_context:
        lines = ["[Relevant conversation context]"]
        pinned = [message for message in conversation_context if message.get("pinned")]
        rolling = [message for message in conversation_context if not message.get("pinned")]

        if pinned:
            lines.append("[Pinned context]")
        for message in pinned:
            sender = str(message.get("sender") or message.get("role") or "unknown")
            content = str(message.get("content") or "").strip()
            if content:
                lines.append(f"- {sender}: {content}")

        if rolling:
            lines.append("[Recent context]")
        for message in rolling:
            sender = str(message.get("sender") or message.get("role") or "unknown")
            content = str(message.get("content") or "").strip()
            if content:
                lines.append(f"- {sender}: {content}")
        if len(lines) > 1:
            messages.append(
                {
                    "role": "user",
                    "content": "\n".join(lines),
                    "sender": "AgentHub",
                }
            )
    for dep_id in task.depends_on:
        result = dep_results[dep_id]
        messages.append(
            {
                "role": "user",
                "content": (
                    f"[Input from {result.assignee} / {dep_id}]\n"
                    f"{content_with_artifact_context(result.content, result.artifact, result.deployment)}"
                ),
                "sender": result.assignee,
            }
        )
    messages.append(
        {
            "role": "user",
            "content": "Use only the context above and return the subtask result directly.",
            "sender": "AgentHub",
        }
    )
    return messages


class TaskGraphExecutor:
    def __init__(
        self,
        dispatcher,
        session,
        session_factory,
        goal: str,
        history: list[dict[str, Any]] | None = None,
        status_callback: StatusCallback | None = None,
    ) -> None:
        self.dispatcher = dispatcher
        self.session = session
        self.session_factory = session_factory
        self.goal = goal
        self.history = list(history or [])
        self.status_callback = status_callback
        self._result_lock = asyncio.Lock()

    async def run_once(self, tasks: list[Task]) -> dict[str, TaskResult]:
        return await self.run_once_with_context(tasks, {})

    async def run_once_with_context(
        self,
        tasks: list[Task],
        prior_results: dict[str, TaskResult],
    ) -> dict[str, TaskResult]:
        _topological_layers(tasks, external_task_ids=set(prior_results))
        task_by_id = {task.id: task for task in tasks}
        results: dict[str, TaskResult] = dict(prior_results)
        current_results: dict[str, TaskResult] = {}
        pending_deps: dict[str, set[str]] = {}
        children: dict[str, list[str]] = defaultdict(list)
        external_ids = set(prior_results)

        for task in tasks:
            deps = {dep_id for dep_id in task.depends_on if dep_id not in external_ids}
            pending_deps[task.id] = deps
            for dep_id in deps:
                children[dep_id].append(task.id)

        running: dict[asyncio.Task[TaskResult], str] = {}

        def schedule(task_id: str) -> None:
            running[asyncio.create_task(self._run_task(task_by_id[task_id], results))] = task_id

        for task_id, deps in pending_deps.items():
            if not deps:
                schedule(task_id)

        while running:
            done, _pending = await asyncio.wait(running.keys(), return_when=asyncio.FIRST_COMPLETED)
            for finished in done:
                task_id = running.pop(finished)
                result = await finished
                newly_ready: list[str] = []
                async with self._result_lock:
                    results[result.task_id] = result
                    current_results[result.task_id] = result
                    for child_id in children[task_id]:
                        pending_deps[child_id].discard(task_id)
                        if not pending_deps[child_id]:
                            newly_ready.append(child_id)
                for child_id in newly_ready:
                    schedule(child_id)

        return current_results

    async def _run_task(self, task: Task, previous_results: dict[str, TaskResult]) -> TaskResult:
        blocking = [
            previous_results[dep_id]
            for dep_id in task.depends_on
            if previous_results[dep_id].status in {TaskStatus.FAILED, TaskStatus.BLOCKED}
        ]
        if blocking:
            blocked_ids = [result.task_id for result in blocking]
            blocked_by = ", ".join(blocked_ids)
            error = f"Blocked by failed dependencies: {blocked_by}"
            await self._emit_status(task, TaskStatus.BLOCKED, error)
            result = TaskResult(
                task_id=task.id,
                assignee=task.assignee,
                status=TaskStatus.BLOCKED,
                content="",
                artifact=None,
                deployment=None,
                error=error,
            )
            async with self.session_factory() as branch_db:
                await self.dispatcher.broadcast_note(
                    self.session,
                    branch_db,
                    f"Task {task.id} blocked because dependencies failed: {blocked_by}",
                    subtype="failure",
                    meta={
                        "task_id": task.id,
                        "assignee": task.assignee,
                        "status": "blocked",
                        "blocked_by": blocked_ids,
                    },
                )
                await _finalize_session(branch_db)
            return result

        await self._emit_status(task, TaskStatus.RUNNING, None)
        prompt = build_worker_prompt(task, self.goal, previous_results, self.history)
        try:
            reply = await self._stream_task_reply(task, prompt, delete_empty_failure=True)
            if self._should_retry_empty_reply(reply):
                retry_prompt = [
                    *prompt,
                    {
                        "role": "system",
                        "content": EMPTY_REPLY_RETRY_PROMPT,
                        "sender": "AgentHub",
                    },
                ]
                reply = await self._stream_task_reply(task, retry_prompt)
            if getattr(reply, "failed", False):
                message = str(getattr(reply, "error", "") or getattr(reply, "content", "") or "Agent reply failed")
                async with self.session_factory() as branch_db:
                    await self.dispatcher.broadcast_note(
                        self.session,
                        branch_db,
                        f"Task {task.id} failed: {message}",
                        subtype="failure",
                        meta={
                            "task_id": task.id,
                            "assignee": task.assignee,
                            "status": "failed",
                            "error": message,
                        },
                    )
                    await _finalize_session(branch_db)
                await self._emit_status(task, TaskStatus.FAILED, message)
                return TaskResult(
                    task_id=task.id,
                    assignee=task.assignee,
                    status=TaskStatus.FAILED,
                    content=str(getattr(reply, "content", "") or ""),
                    artifact=getattr(reply, "artifact", None),
                    deployment=getattr(reply, "deployment", None),
                    error=message,
                )
            if self._is_empty_reply(reply):
                message = EMPTY_REPLY_MESSAGE
                async with self.session_factory() as branch_db:
                    await self.dispatcher.broadcast_note(
                        self.session,
                        branch_db,
                        f"Task {task.id} failed: {message}",
                        subtype="failure",
                        meta={
                            "task_id": task.id,
                            "assignee": task.assignee,
                            "status": "failed",
                            "error": message,
                        },
                    )
                    await _finalize_session(branch_db)
                await self._emit_status(task, TaskStatus.FAILED, message)
                return TaskResult(
                    task_id=task.id,
                    assignee=task.assignee,
                    status=TaskStatus.FAILED,
                    content="",
                    artifact=None,
                    deployment=None,
                    error=message,
                )
            await self._emit_status(task, TaskStatus.OK, None)
            return TaskResult(
                task_id=task.id,
                assignee=task.assignee,
                status=TaskStatus.OK,
                content=reply.content,
                artifact=reply.artifact,
                deployment=reply.deployment,
                error=None,
            )
        except Exception as exc:
            message = str(exc)
            async with self.session_factory() as branch_db:
                await self.dispatcher.broadcast_note(
                    self.session,
                    branch_db,
                    f"Task {task.id} failed: {message}",
                    subtype="failure",
                    meta={
                        "task_id": task.id,
                        "assignee": task.assignee,
                        "status": "failed",
                        "error": message,
                    },
                )
                await _finalize_session(branch_db)
            await self._emit_status(task, TaskStatus.FAILED, message)
            return TaskResult(
                task_id=task.id,
                assignee=task.assignee,
                status=TaskStatus.FAILED,
                content="",
                artifact=None,
                deployment=None,
                error=message,
            )

    async def _stream_task_reply(
        self,
        task: Task,
        prompt: list[dict[str, Any]],
        *,
        delete_empty_failure: bool = False,
    ) -> Any:
        async with self.session_factory() as branch_db:
            reply = await self.dispatcher._stream_agent_reply(
                session=self.session,
                model_name=task.assignee,
                history=prompt,
                user_content="",
                db_session=branch_db,
                task_id=task.id,
                delete_empty_failure=delete_empty_failure,
            )
            await _finalize_session(branch_db)
        return reply

    @staticmethod
    def _is_empty_reply(reply: Any) -> bool:
        return (
            not str(getattr(reply, "content", "") or "").strip()
            and not getattr(reply, "artifact", None)
            and not getattr(reply, "deployment", None)
        )

    @classmethod
    def _should_retry_empty_reply(cls, reply: Any) -> bool:
        error = str(getattr(reply, "error", "") or "")
        return cls._is_empty_reply(reply) or error == EMPTY_PROVIDER_RESPONSE_ERROR

    async def _emit_status(self, task: Task, status: TaskStatus, error: str | None) -> None:
        if self.status_callback is None:
            return
        try:
            result = self.status_callback(task, status, error)
            if inspect.isawaitable(result):
                await result
        except Exception:
            return


def _topological_layers(tasks: list[Task], external_task_ids: set[str] | None = None) -> list[list[Task]]:
    task_by_id = {task.id: task for task in tasks}
    if len(task_by_id) != len(tasks):
        raise PMRuntimeError("duplicate task id")

    external_ids = set(external_task_ids or set())
    indegree = {task.id: 0 for task in tasks}
    children: dict[str, list[str]] = defaultdict(list)
    for task in tasks:
        for dep_id in task.depends_on:
            if dep_id in external_ids:
                continue
            if dep_id not in task_by_id:
                raise PMRuntimeError(f"missing dependency {dep_id} for task {task.id}")
            indegree[task.id] += 1
            children[dep_id].append(task.id)

    ready = deque(task_id for task_id, count in indegree.items() if count == 0)
    layers: list[list[Task]] = []
    visited = 0
    while ready:
        current_ids = list(ready)
        ready.clear()
        layers.append([task_by_id[task_id] for task_id in current_ids])
        visited += len(current_ids)
        for task_id in current_ids:
            for child_id in children[task_id]:
                indegree[child_id] -= 1
                if indegree[child_id] == 0:
                    ready.append(child_id)

    if visited != len(tasks):
        raise PMRuntimeError("task graph contains a cycle")
    return layers


async def _finalize_session(db_session: Any) -> None:
    if hasattr(db_session, "commit"):
        await db_session.commit()
    else:
        await db_session.flush()

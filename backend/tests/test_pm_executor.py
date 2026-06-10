import asyncio
import time
from dataclasses import dataclass

from backend.services.pm.executor import TaskGraphExecutor, TaskResult, TaskStatus, build_worker_prompt
from backend.services.pm.schema import Task


@dataclass
class _Reply:
    content: str
    artifact: dict | None = None
    deployment: dict | None = None
    failed: bool = False
    error: str | None = None


@dataclass
class _Session:
    id: int = 1


class _BranchSession:
    _next_id = 0

    def __init__(self, seen_ids):
        type(self)._next_id += 1
        self.id = type(self)._next_id
        self.seen_ids = seen_ids

    async def __aenter__(self):
        self.seen_ids.append(self.id)
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def flush(self):
        return None


class _SessionFactory:
    def __init__(self):
        self.seen_ids = []

    def __call__(self):
        return _BranchSession(self.seen_ids)


class _Dispatcher:
    def __init__(self, *, delay=0.0, delays=None, fail=None):
        self.delay = delay
        self.delays = dict(delays or {})
        self.fail = set(fail or [])
        self.failed_reply = set()
        self.empty_reply = set()
        self.empty_once = set()
        self.calls = []
        self.started = {}
        self.finished = {}
        self.notes = []

    async def _stream_agent_reply(
        self,
        *,
        session,
        model_name,
        history,
        user_content,
        db_session,
        agent_override=None,
        task_id=None,
        delete_empty_failure=False,
    ):
        self.calls.append(
            {
                "model_name": model_name,
                "history": history,
                "user_content": user_content,
                "db_session_id": getattr(db_session, "id", None),
                "task_id": task_id,
                "delete_empty_failure": delete_empty_failure,
            }
        )
        self.started[model_name] = time.perf_counter()
        delay = self.delays.get(model_name, self.delay)
        if delay:
            await asyncio.sleep(delay)
        if model_name in self.fail:
            raise RuntimeError(f"{model_name} boom")
        self.finished[model_name] = time.perf_counter()
        if model_name in self.failed_reply:
            return _Reply(content=f"{model_name} provider error", failed=True, error=f"{model_name} provider error")
        if model_name in self.empty_once:
            self.empty_once.remove(model_name)
            return _Reply(content="")
        if model_name in self.empty_reply:
            return _Reply(content="")
        return _Reply(content=f"{model_name} output")

    async def broadcast_note(self, session, db_session, content, *, subtype=None, meta=None):
        self.notes.append({
            "content": content,
            "db_session_id": getattr(db_session, "id", None),
            "subtype": subtype,
            "meta": meta,
        })


def _task(task_id, assignee="Qwen", depends_on=None):
    return Task(
        id=task_id,
        title=f"title {task_id}",
        assignee=assignee,
        depends_on=list(depends_on or []),
        done_when=f"done {task_id}",
    )


def _run(coro):
    return asyncio.run(coro)


def test_single_node():
    async def run():
        dispatcher = _Dispatcher()
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        results = await executor.run_once([_task("t1", "Qwen")])

        assert len(dispatcher.calls) == 1
        assert results["t1"].status is TaskStatus.OK
        assert results["t1"].content == "Qwen output"

    _run(run())


def test_status_callback_marks_running_and_ok():
    async def run():
        seen = []

        async def on_status(task, status, error):
            seen.append((task.id, status, error))

        dispatcher = _Dispatcher()
        executor = TaskGraphExecutor(
            dispatcher,
            _Session(),
            _SessionFactory(),
            "goal",
            status_callback=on_status,
        )

        await executor.run_once([_task("t1", "Qwen")])

        assert seen == [("t1", TaskStatus.RUNNING, None), ("t1", TaskStatus.OK, None)]

    _run(run())


def test_dependency_order():
    async def run():
        dispatcher = _Dispatcher()
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        await executor.run_once([_task("t1", "Claude"), _task("t2", "BugWe", depends_on=["t1"])])

        assert [call["model_name"] for call in dispatcher.calls] == ["Claude", "BugWe"]

    _run(run())


def test_worker_message_receives_task_id():
    async def run():
        dispatcher = _Dispatcher()
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        await executor.run_once([_task("t1", "Claude")])

        assert dispatcher.calls[0]["task_id"] == "t1"
        assert dispatcher.calls[0]["delete_empty_failure"] is True

    _run(run())


def test_parallel_layer():
    async def run():
        dispatcher = _Dispatcher(delay=0.05)
        factory = _SessionFactory()
        executor = TaskGraphExecutor(dispatcher, _Session(), factory, "goal")

        await executor.run_once([_task("t1", "Claude"), _task("t2", "BugWe")])

        assert abs(dispatcher.started["Claude"] - dispatcher.started["BugWe"]) < 0.05
        assert len(set(call["db_session_id"] for call in dispatcher.calls)) == 2

    _run(run())


def test_dependent_task_released_without_waiting_for_sibling_layer():
    async def run():
        dispatcher = _Dispatcher(delays={"Claude": 0.01, "BugWe": 0.12, "Codex": 0.01})
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        await executor.run_once(
            [
                _task("t1", "Claude"),
                _task("t2", "BugWe"),
                _task("t3", "Codex", depends_on=["t1"]),
            ]
        )

        assert dispatcher.started["Codex"] >= dispatcher.finished["Claude"]
        assert dispatcher.started["Codex"] < dispatcher.finished["BugWe"]

    _run(run())


def test_worker_receives_compacted_context_without_sibling_tasks():
    async def run():
        dispatcher = _Dispatcher()
        history = [
            {
                "role": "assistant",
                "content": "Previous result: a countdown page artifact named index.html.",
                "sender": "Qwen",
            }
        ]
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "GLOBAL GOAL", history)
        tasks = [
            _task("t1", "Claude"),
            _task("t2", "BugWe", depends_on=["t1"]),
            _task("t3", "Codex"),
        ]

        await executor.run_once(tasks)

        t2_call = next(call for call in dispatcher.calls if call["model_name"] == "BugWe")
        prompt_text = "\n".join(message["content"] for message in t2_call["history"])
        assert "GLOBAL GOAL" in prompt_text
        assert "title t2" in prompt_text
        assert "done t2" in prompt_text
        assert "Previous result: a countdown page artifact named index.html." in prompt_text
        assert "Claude output" in prompt_text
        assert "title t3" not in prompt_text
        assert "done t3" not in prompt_text

    _run(run())


def test_worker_prompt_marks_pinned_context_separately():
    prompt = build_worker_prompt(
        _task("t1", "Qwen"),
        "GLOBAL GOAL",
        {},
        [
            {
                "role": "assistant",
                "content": "PINNED_MEMORY: product name is Atlas.",
                "sender": "Qwen",
                "pinned": True,
            },
            {
                "role": "assistant",
                "content": "recent clue",
                "sender": "BugWe",
            },
        ],
    )

    text = "\n".join(message["content"] for message in prompt)
    assert "[Relevant conversation context]" in text
    assert "[Pinned context]" in text
    assert "[Recent context]" in text
    assert text.index("[Pinned context]") < text.index("[Recent context]")
    assert "PINNED_MEMORY: product name is Atlas." in text
    assert "recent clue" in text


def test_dep_output_injected():
    async def run():
        dispatcher = _Dispatcher()
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        await executor.run_once([_task("t1", "Claude"), _task("t2", "BugWe", depends_on=["t1"])])

        t2_call = next(call for call in dispatcher.calls if call["model_name"] == "BugWe")
        assert "Claude output" in "\n".join(message["content"] for message in t2_call["history"])

    _run(run())


def test_prior_round_dependency_output_injected():
    async def run():
        dispatcher = _Dispatcher()
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")
        prior = {
            "t1": TaskResult(
                task_id="t1",
                assignee="Qwen",
                status=TaskStatus.OK,
                content="prior round output",
                artifact=None,
                deployment=None,
            )
        }

        results = await executor.run_once_with_context([_task("t2", depends_on=["t1"])], prior)

        assert results["t2"].status is TaskStatus.OK
        prompt = "\n".join(message["content"] for message in dispatcher.calls[0]["history"])
        assert "prior round output" in prompt

    _run(run())


def test_task_failure_isolated():
    async def run():
        dispatcher = _Dispatcher(fail={"Claude"})
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        results = await executor.run_once([_task("t1", "Claude"), _task("t2", "BugWe")])

        assert results["t1"].status is TaskStatus.FAILED
        assert "boom" in results["t1"].error
        assert results["t2"].status is TaskStatus.OK
        assert any(call["model_name"] == "BugWe" for call in dispatcher.calls)

    _run(run())


def test_provider_error_reply_marks_task_failed():
    async def run():
        dispatcher = _Dispatcher()
        dispatcher.failed_reply.add("Claude")
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        results = await executor.run_once([_task("t1", "Claude")])

        assert results["t1"].status is TaskStatus.FAILED
        assert "provider error" in results["t1"].error
        assert dispatcher.notes[-1]["meta"]["status"] == "failed"

    _run(run())


def test_empty_reply_marks_task_failed():
    async def run():
        dispatcher = _Dispatcher()
        dispatcher.empty_reply.add("Qwen")
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        results = await executor.run_once([_task("t1", "Qwen")])

        assert results["t1"].status is TaskStatus.FAILED
        assert "no content or artifact" in results["t1"].error
        assert dispatcher.notes[-1]["meta"]["status"] == "failed"

    _run(run())


def test_empty_reply_retries_once_and_uses_second_result():
    async def run():
        dispatcher = _Dispatcher()
        dispatcher.empty_once.add("Qwen")
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        results = await executor.run_once([_task("t1", "Qwen")])

        assert results["t1"].status is TaskStatus.OK
        assert results["t1"].content == "Qwen output"
        assert [call["model_name"] for call in dispatcher.calls] == ["Qwen", "Qwen"]
        assert dispatcher.calls[0]["delete_empty_failure"] is True
        assert dispatcher.calls[1]["delete_empty_failure"] is False
        retry_prompt = "\n".join(message["content"] for message in dispatcher.calls[1]["history"])
        assert "previous response for this subtask was empty" in retry_prompt
        assert not dispatcher.notes

    _run(run())


def test_blocked_on_failed_dep():
    async def run():
        dispatcher = _Dispatcher(fail={"Claude"})
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        results = await executor.run_once([_task("t1", "Claude"), _task("t2", "BugWe", depends_on=["t1"])])

        assert results["t1"].status is TaskStatus.FAILED
        assert results["t2"].status is TaskStatus.BLOCKED
        assert [call["model_name"] for call in dispatcher.calls] == ["Claude"]

    _run(run())


def test_status_callback_marks_failed_and_blocked():
    async def run():
        seen = []

        async def on_status(task, status, error):
            seen.append((task.id, status, error))

        dispatcher = _Dispatcher(fail={"Claude"})
        executor = TaskGraphExecutor(
            dispatcher,
            _Session(),
            _SessionFactory(),
            "goal",
            status_callback=on_status,
        )

        await executor.run_once([_task("t1", "Claude"), _task("t2", "BugWe", depends_on=["t1"])])

        compact = [(task_id, status) for task_id, status, _error in seen]
        assert compact == [
            ("t1", TaskStatus.RUNNING),
            ("t1", TaskStatus.FAILED),
            ("t2", TaskStatus.BLOCKED),
        ]
        assert "boom" in seen[1][2]
        assert "Blocked by failed dependencies" in seen[2][2]

    _run(run())


def test_status_broadcast():
    async def run():
        dispatcher = _Dispatcher(fail={"Claude"})
        executor = TaskGraphExecutor(dispatcher, _Session(), _SessionFactory(), "goal")

        await executor.run_once([_task("t1", "Claude"), _task("t2", "BugWe", depends_on=["t1"])])

        assert len(dispatcher.notes) == 2
        assert "failed" in dispatcher.notes[0]["content"]
        assert "blocked" in dispatcher.notes[1]["content"]

    _run(run())

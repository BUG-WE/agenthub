import asyncio
from dataclasses import dataclass

from backend.services.pm.executor import TaskResult, TaskStatus
from backend.services.pm.scheduler import (
    PMScheduler,
    build_final_summary_note,
    build_plan_analysis_note,
    build_review_prompt_messages,
)
from backend.services.pm.schema import Task, TaskPlan, Verdict


@dataclass
class _Reply:
    content: str
    artifact: dict | None = None
    deployment: dict | None = None


@dataclass
class _Session:
    id: int = 1


class _BranchSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def flush(self):
        return None


class _SessionFactory:
    def __call__(self):
        return _BranchSession()


class _Dispatcher:
    def __init__(self, verdicts=None):
        self.verdicts = list(verdicts or ['{"verdict":"done"}'])
        self.review_calls = []
        self.notes = []
        self.note_subtypes = []
        self.note_metas = []

    async def _collect_agent_reply(self, *, model_name, history, user_content, db_session, agent_override=None):
        self.review_calls.append({"model_name": model_name, "history": history, "agent_override": agent_override})
        content = self.verdicts.pop(0) if self.verdicts else '{"verdict":"done"}'
        return _Reply(content=content)

    async def broadcast_note(self, session, db_session, content, *, subtype=None, meta=None):
        self.notes.append(content)
        self.note_subtypes.append(subtype)
        self.note_metas.append(meta)


class _Executor:
    def __init__(self, batches=None):
        self.batches = list(batches or [])
        self.calls = []
        self.context_calls = []

    async def run_once(self, tasks):
        self.calls.append(list(tasks))
        if self.batches:
            return self.batches.pop(0)
        return {task.id: _result(task.id, task.assignee) for task in tasks}

    async def run_once_with_context(self, tasks, prior_results):
        self.context_calls.append(dict(prior_results))
        return await self.run_once(tasks)


def _task(task_id, assignee="Qwen", depends_on=None):
    return Task(
        id=task_id,
        title=f"title {task_id}",
        assignee=assignee,
        depends_on=list(depends_on or []),
        done_when=f"done {task_id}",
    )


def _plan(tasks=None):
    return TaskPlan(version=1, strategy="plan", goal="finish", tasks=list(tasks or [_task("t1")]))


def _result(task_id, assignee="Qwen", status=TaskStatus.OK, content=None, error=None):
    return TaskResult(
        task_id=task_id,
        assignee=assignee,
        status=status,
        content=content if content is not None else f"{task_id} output",
        artifact=None,
        deployment=None,
        error=error,
    )


def _scheduler(*, dispatcher=None, executor=None, reviewer=None, max_rounds=3):
    return PMScheduler(
        dispatcher=dispatcher or _Dispatcher(),
        session=_Session(),
        session_factory=_SessionFactory(),
        available_agents={"Qwen", "BugWe", "Claude", "Codex"},
        executor=executor or _Executor(),
        reviewer=reviewer,
        max_rounds=max_rounds,
    )


def _run(coro):
    return asyncio.run(coro)


def test_done_stops():
    async def run():
        executor = _Executor()
        scheduler = _scheduler(executor=executor, reviewer=lambda *_: Verdict(verdict="done"))

        await scheduler.run(_plan())

        assert len(executor.calls) == 1

    _run(run())


def test_plan_analysis_note_explains_plan_shape():
    plan = _plan([_task("t1", assignee="Qwen"), _task("t2", assignee="BugWe", depends_on=["t1"])])

    note, meta = build_plan_analysis_note(plan)

    assert note.startswith("PM 分析：")
    assert "2 个任务协作" in note
    assert "t1 · Qwen" in note
    assert "t2 · BugWe" in note
    assert "依赖 t1" in note

    assert meta["subtype"] == "plan_analysis"
    assert meta["single"] is False
    assert [t["id"] for t in meta["tasks"]] == ["t1", "t2"]
    assert meta["tasks"][0]["assignee"] == "Qwen"
    assert meta["tasks"][1]["depends_on"] == ["t1"]


def test_final_summary_note_reports_statuses_and_outputs():
    plan = _plan([_task("t1", assignee="Qwen"), _task("t2", assignee="BugWe", depends_on=["t1"])])
    note, meta = build_final_summary_note(
        plan,
        {
            "t1": _result("t1", "Qwen", status=TaskStatus.OK, content="draft is ready"),
            "t2": _result("t2", "BugWe", status=TaskStatus.FAILED, content="", error="boom"),
        },
    )

    assert note.startswith("PM 总结：")
    assert "完成 1 / 失败 1 / 受阻 0" in note
    assert "t1 [完成] Qwen" in note
    # Summary deliberately does NOT echo the worker body — the agent
    # bubble above already shows the full text. Brief is a short label.
    assert "draft is ready" not in note
    assert "已交付" in note
    assert "t2 [失败] BugWe" in note
    assert "boom" in note

    assert meta["subtype"] == "summary"
    assert meta["counts"] == {"ok": 1, "failed": 1, "blocked": 0}
    assert meta["headline"] == "还有未完成项"
    statuses = {item["id"]: item["status"] for item in meta["items"]}
    assert statuses == {"t1": "ok", "t2": "failed"}
    errors = {item["id"]: item["error"] for item in meta["items"]}
    assert errors["t2"] == "boom"
    briefs = {item["id"]: item["brief"] for item in meta["items"]}
    # Successful pure-text task → short marker, not the worker body.
    assert briefs["t1"] == "已交付"
    # Failed task → carries the error string.
    assert "boom" in briefs["t2"]


def test_rework_adds_round():
    async def run():
        rework_task = _task("t2", assignee="BugWe", depends_on=["t1"])
        verdicts = [Verdict(verdict="rework", tasks=[rework_task]), Verdict(verdict="done")]

        async def reviewer(_goal, _results, _round_no):
            return verdicts.pop(0)

        executor = _Executor()
        scheduler = _scheduler(executor=executor, reviewer=reviewer)

        await scheduler.run(_plan([_task("t1")]))

        assert len(executor.calls) == 2
        assert [task.id for task in executor.calls[1]] == ["t2"]
        assert "t1" in executor.context_calls[1]

    _run(run())


def test_failed_task_triggers_rework():
    async def run():
        first = {"t1": _result("t1", "Claude", status=TaskStatus.FAILED, content="", error="boom")}
        rework_task = _task("t2", assignee="BugWe", depends_on=["t1"])
        dispatcher = _Dispatcher(
            [
                '{"verdict":"rework","tasks":[{"id":"t2","title":"retry","assignee":"BugWe","depends_on":["t1"],"done_when":"ok"}]}',
                '{"verdict":"done"}',
            ]
        )
        executor = _Executor([first])
        scheduler = _scheduler(dispatcher=dispatcher, executor=executor)

        await scheduler.run(_plan([_task("t1", assignee="Claude")]))

        review_text = dispatcher.review_calls[0]["history"][1]["content"]
        assert dispatcher.review_calls[0]["agent_override"]["guided_json"]["title"] == "Verdict"
        assert "t1 [failed]" in review_text
        assert "boom" in review_text
        assert [task.id for task in executor.calls[1]] == [rework_task.id]

    _run(run())


def test_review_sees_status():
    messages = build_review_prompt_messages(
        _plan([_task("t1"), _task("t2"), _task("t3")]),
        {
            "t1": _result("t1", status=TaskStatus.OK),
            "t2": _result("t2", status=TaskStatus.FAILED, error="bad"),
            "t3": _result("t3", status=TaskStatus.BLOCKED, error="blocked"),
        },
        1,
        [{"role": "user", "sender": "User", "content": "full history for PM only"}],
        {"Qwen", "BugWe"},
    )

    text = messages[1]["content"]
    assert "TaskPlan:" in text
    assert "Current group members available for rework tasks: BugWe, Qwen" in text
    assert "Claude" not in messages[0]["content"]
    assert "full history for PM only" in text
    assert "t1 [ok]" in text
    assert "t2 [failed]" in text
    assert "t3 [blocked]" in text


def test_review_marks_pinned_context_separately():
    messages = build_review_prompt_messages(
        _plan([_task("t1")]),
        {"t1": _result("t1", status=TaskStatus.OK)},
        1,
        [
            {
                "role": "assistant",
                "sender": "Qwen",
                "content": "PINNED_MEMORY: product name is Atlas.",
                "pinned": True,
            },
            {
                "role": "assistant",
                "sender": "BugWe",
                "content": "recent implementation note",
            },
        ],
        {"Qwen", "BugWe"},
    )

    text = messages[1]["content"]
    assert "Pinned long-term context anchors:" in text
    assert "Recent conversation history summary:" in text
    assert text.index("Pinned long-term context anchors:") < text.index("Recent conversation history summary:")
    assert "PINNED_MEMORY: product name is Atlas." in text
    assert "recent implementation note" in text


def test_max_rounds_guard():
    async def run():
        async def reviewer(_goal, _results, round_no):
            return Verdict(verdict="rework", tasks=[_task(f"t{round_no + 1}", depends_on=[f"t{round_no}"])])

        executor = _Executor()
        scheduler = _scheduler(executor=executor, reviewer=reviewer, max_rounds=2)

        await scheduler.run(_plan([_task("t1")]))

        assert len(executor.calls) == 2
        assert any("maximum PM rounds" in note for note in scheduler.dispatcher.notes)

    _run(run())


def test_verdict_parse_fail_is_conservative():
    async def run():
        dispatcher = _Dispatcher(["not json"])
        executor = _Executor()
        scheduler = _scheduler(dispatcher=dispatcher, executor=executor)

        await scheduler.run(_plan())

        assert len(executor.calls) == 1

    _run(run())


def test_scheduler_emits_final_summary_note():
    async def run():
        dispatcher = _Dispatcher()
        executor = _Executor()
        scheduler = _scheduler(dispatcher=dispatcher, executor=executor)

        await scheduler.run(_plan([_task("t1")]))

        assert any(note.startswith("PM 总结：") for note in dispatcher.notes)
        assert any("t1 [完成]" in note for note in dispatcher.notes)

    _run(run())

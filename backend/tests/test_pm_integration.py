import asyncio
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.models import Base, ChatMessage, ChatSession
from backend.services.dispatcher import AgentDispatcher


SINGLE_PLAN = (
    '{"version":1,"strategy":"single","goal":"answer",'
    '"tasks":[{"id":"t1","title":"answer directly","assignee":"Qwen","depends_on":[],"done_when":"answered"}]}'
)

PLAN_PLAN = (
    '{"version":1,"strategy":"plan","goal":"ship",'
    '"tasks":[{"id":"t1","title":"draft","assignee":"Qwen","depends_on":[],"done_when":"drafted"}]}'
)


@dataclass
class _Reply:
    content: str
    artifact: dict | None = None
    deployment: dict | None = None


class _Manager:
    def __init__(self):
        self.payloads = []

    async def broadcast_session(self, session_id, payload):
        self.payloads.append(payload)


class _Dispatcher(AgentDispatcher):
    def __init__(self, manager=None, replies=None, legacy_passthrough=False):
        super().__init__(manager)
        self.replies = list(replies or [])
        self.stream_calls = []
        self.legacy_calls = 0
        self.legacy_histories = []
        self.scheduler_runs = []
        self.legacy_passthrough = legacy_passthrough

    async def _collect_agent_reply(self, *, model_name, history, user_content, db_session, agent_override=None):
        self.stream_calls.append({"model_name": model_name, "history": history, "user_content": user_content, "agent_override": agent_override, "synthetic": True})
        if self.replies:
            content = self.replies.pop(0)
        else:
            content = f"{model_name} reply"
        return _Reply(content=content)

    async def _stream_agent_reply(self, *, session, model_name, history, user_content, db_session, agent_override=None):
        self.stream_calls.append({"model_name": model_name, "history": history, "user_content": user_content, "agent_override": agent_override, "synthetic": False})
        if self.replies:
            content = self.replies.pop(0)
        else:
            content = f"{model_name} reply"
        return _Reply(content=content)

    async def _run_group_flow_legacy(self, session, history, user_content, db_session):
        self.legacy_calls += 1
        self.legacy_histories.append(history)
        if self.legacy_passthrough:
            return await super()._run_group_flow_legacy(session, history, user_content, db_session)


class _SchedulerStub:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    async def run(self, plan):
        self.kwargs["dispatcher"].scheduler_runs.append(plan)
        return {}


async def _with_db(fn):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        async with session_factory() as db_session:
            session = ChatSession(name="Group", type="group", agents=["Orchestrator", "Qwen", "BugWe"])
            db_session.add(session)
            await db_session.flush()
            return await fn(db_session, session)
    finally:
        await engine.dispose()


def _run(coro):
    return asyncio.run(coro)


def test_flag_off_uses_legacy(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "false")
            dispatcher = _Dispatcher(replies=[SINGLE_PLAN], legacy_passthrough=True)

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert dispatcher.legacy_calls == 1
            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Orchestrator", "Qwen", "BugWe"]
            assert "任务协调器" in dispatcher.stream_calls[0]["agent_override"]["system_prompt"]
            assert "project manager" not in dispatcher.stream_calls[0]["agent_override"]["system_prompt"]

        await _with_db(scenario)

    _run(run())


def test_single_emits_note_then_one_agent(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=[SINGLE_PLAN, "worker done"])

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Orchestrator", "Qwen"]
            assert dispatcher.stream_calls[0]["synthetic"] is True
            assert dispatcher.stream_calls[1]["synthetic"] is False
            assert dispatcher.stream_calls[0]["agent_override"]["guided_json"]["title"] == "TaskPlan"
            worker_prompt = "\n".join(message["content"] for message in dispatcher.stream_calls[1]["history"])
            assert "answer" in worker_prompt
            assert "answer directly" in worker_prompt
            assert '"strategy"' not in worker_prompt
            assert [payload["kind"] for payload in manager.payloads] == ["task_plan", "note"]
            assert manager.payloads[-1]["content"] == "PM 决定：直接由 Qwen 处理"

        await _with_db(scenario)

    _run(run())


def test_simple_greeting_uses_local_single_plan(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=["worker done"])

            await dispatcher._run_group_flow(session, [], "你好", db_session)

            assert dispatcher.legacy_calls == 0
            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Qwen"]
            assert dispatcher.stream_calls[0]["synthetic"] is False
            assert [payload["kind"] for payload in manager.payloads] == ["task_plan", "note"]

        await _with_db(scenario)

    _run(run())


def test_env_unset_defaults_to_pm_scheduler(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.delenv("AGENTHUB_USE_PM_SCHEDULER", raising=False)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=[SINGLE_PLAN, "worker done"])

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert dispatcher.legacy_calls == 0
            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Orchestrator", "Qwen"]
            assert [payload["kind"] for payload in manager.payloads] == ["task_plan", "note"]

        await _with_db(scenario)

    _run(run())


def test_pm_planning_context_is_compacted(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            long_secret = "FULL_HISTORY_SECRET_" + ("x" * 5000)
            history = [
                {"role": "user", "content": long_secret, "sender": "User", "kind": "message"},
                {"role": "assistant", "content": "PM scheduler fallback: old error", "sender": "AgentHub", "kind": "fallback"},
                {"role": "assistant", "content": "recent useful clue", "sender": "Qwen", "kind": "message"},
            ]
            dispatcher = _Dispatcher(replies=[SINGLE_PLAN, "worker done"])

            await dispatcher._run_group_flow(session, history, "build a tiny thing", db_session)

            planning_call = dispatcher.stream_calls[0]
            prompt_text = "\n".join(message["content"] for message in planning_call["history"])
            assert planning_call["model_name"] == "Orchestrator"
            assert planning_call["synthetic"] is True
            assert "build a tiny thing" in prompt_text
            assert "recent useful clue" in prompt_text
            assert "FULL_HISTORY_SECRET_" in prompt_text
            assert long_secret not in prompt_text
            assert "old error" not in prompt_text
            assert len(prompt_text) < 3500

        await _with_db(scenario)

    _run(run())


def test_plan_runs_scheduler(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            dispatcher = _Dispatcher(replies=[PLAN_PLAN])

            await dispatcher._run_group_flow(session, [], "build this", db_session)

            assert len(dispatcher.scheduler_runs) == 1
            assert dispatcher.scheduler_runs[0].strategy.value == "plan"

        await _with_db(scenario)

    _run(run())


def test_mention_bypasses_pm(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            dispatcher = _Dispatcher(replies=["direct reply"], legacy_passthrough=True)

            await dispatcher._run_group_flow(session, [], "@Qwen please answer", db_session)

            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Qwen"]
            assert dispatcher.legacy_calls == 1

        await _with_db(scenario)

    _run(run())


def test_parse_failure_falls_back(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=["not json"])

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert dispatcher.legacy_calls == 1
            assert any(payload.get("kind") == "fallback" for payload in manager.payloads)
            result = await db_session.execute(select(ChatMessage).where(ChatMessage.kind == "fallback"))
            assert result.scalar_one_or_none() is not None

        await _with_db(scenario)

    _run(run())


def test_fallback_legacy_history_is_compacted(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            long_secret = "LEGACY_FALLBACK_SECRET_" + ("x" * 6000)
            history = [
                {"role": "user", "content": long_secret, "sender": "User", "kind": "message"},
                {"role": "assistant", "content": "PM scheduler fallback: old error", "sender": "AgentHub", "kind": "fallback"},
                {"role": "assistant", "content": "recent legacy clue", "sender": "Qwen", "kind": "message"},
            ]
            dispatcher = _Dispatcher(replies=["not json"])

            await dispatcher._run_group_flow(session, history, "please answer this", db_session)

            assert dispatcher.legacy_calls == 1
            fallback_text = "\n".join(message["content"] for message in dispatcher.legacy_histories[0])
            assert "recent legacy clue" in fallback_text
            assert "LEGACY_FALLBACK_SECRET_" in fallback_text
            assert long_secret not in fallback_text
            assert "old error" not in fallback_text
            assert len(fallback_text) < 4200

        await _with_db(scenario)

    _run(run())


def test_runtime_failure_does_not_fallback(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")

            class RuntimeFailureScheduler:
                def __init__(self, **_kwargs):
                    pass

                async def run(self, _plan):
                    raise RuntimeError("executor failed")

            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", RuntimeFailureScheduler)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=[PLAN_PLAN])

            try:
                await dispatcher._run_group_flow(session, [], "build this", db_session)
            except RuntimeError as exc:
                assert "executor failed" in str(exc)
            else:
                raise AssertionError("runtime execution failure should not be converted to legacy fallback")

            assert dispatcher.legacy_calls == 0
            assert not any(payload.get("kind") == "fallback" for payload in manager.payloads)

        await _with_db(scenario)

    _run(run())


def test_runtime_value_error_does_not_fallback(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")

            class RuntimeValueErrorScheduler:
                def __init__(self, **_kwargs):
                    pass

                async def run(self, _plan):
                    raise ValueError("executor value error")

            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", RuntimeValueErrorScheduler)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=[PLAN_PLAN])

            try:
                await dispatcher._run_group_flow(session, [], "build this", db_session)
            except ValueError as exc:
                assert "executor value error" in str(exc)
            else:
                raise AssertionError("execution ValueError should not be converted to legacy fallback")

            assert dispatcher.legacy_calls == 0
            assert not any(payload.get("kind") == "fallback" for payload in manager.payloads)

        await _with_db(scenario)

    _run(run())

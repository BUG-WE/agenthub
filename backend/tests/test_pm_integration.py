import asyncio
import json
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.models import AppSetting, Base, ChatMessage, ChatSession
from backend.services.dispatcher import AgentDispatcher
from backend.services.artifacts import content_with_artifact_context


SINGLE_PLAN = (
    '{"version":1,"strategy":"single","goal":"answer",'
    '"tasks":[{"id":"t1","title":"answer directly","assignee":"Qwen","depends_on":[],"done_when":"answered"}]}'
)

PLAN_PLAN = (
    '{"version":1,"strategy":"plan","goal":"ship",'
    '"tasks":[{"id":"t1","title":"draft","assignee":"Qwen","depends_on":[],"done_when":"drafted"}]}'
)

GRAPH_PLAN = (
    '{"version":1,"strategy":"plan","goal":"ship",'
    '"steps":[{"id":"t1","title":"draft","kind":"produce","depends_on":[],"done_when":"drafted"}]}'
)

GRAPH_SINGLE = (
    '{"version":1,"strategy":"single","goal":"answer",'
    '"steps":[{"id":"t1","title":"answer directly","kind":"answer","depends_on":[],"done_when":"answered"}]}'
)

OUT_OF_GROUP_PLAN = (
    '{"version":1,"strategy":"single","goal":"answer",'
    '"tasks":[{"id":"t1","title":"answer directly","assignee":"Claude","depends_on":[],"done_when":"answered"}]}'
)


@dataclass
class _Reply:
    content: str
    artifact: dict | None = None
    deployment: dict | None = None
    failed: bool = False
    error: str | None = None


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
        self.stream_calls.append(
            {
                "model_name": model_name,
                "history": history,
                "user_content": user_content,
                "agent_override": agent_override,
                "synthetic": False,
                "task_id": task_id,
                "delete_empty_failure": delete_empty_failure,
            }
        )
        if self.replies:
            content = self.replies.pop(0)
        else:
            content = f"{model_name} reply"
        if delete_empty_failure and not str(content or "").strip() and self._manager is not None:
            await self._manager.broadcast_session(
                session.id,
                {"type": "message_deleted", "session_id": session.id, "id": 9000 + len(self.stream_calls)},
            )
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
        callback = self.kwargs.get("status_callback")
        if callback is not None and plan.tasks:
            await callback(plan.tasks[0], "running", None)
            await callback(plan.tasks[0], "ok", None)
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


def _payload_kinds(payloads):
    return [payload["kind"] for payload in payloads]


def _note_contents(payloads):
    return [payload["content"] for payload in payloads if payload.get("kind") == "note"]


def _first_task_plan_payload(payloads):
    for payload in payloads:
        if payload.get("kind") == "task_plan":
            return json.loads(payload["content"])
    raise AssertionError("missing task_plan payload")


def _task_plan_statuses(payloads):
    statuses = []
    for payload in payloads:
        if payload.get("kind") != "task_plan":
            continue
        task = json.loads(payload["content"])["tasks"][0]
        statuses.append(task.get("status", "pending"))
    return statuses


def _task_plan_message_ids(payloads):
    return [payload["id"] for payload in payloads if payload.get("kind") == "task_plan"]


def _compile_replies(plan_json=SINGLE_PLAN, graph_json=GRAPH_SINGLE, worker_reply="worker done", retry_reply=None):
    replies = [graph_json, plan_json, worker_reply]
    if retry_reply is not None:
        replies.append(retry_reply)
    return replies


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
            dispatcher = _Dispatcher(manager=manager, replies=_compile_replies())

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Orchestrator", "Orchestrator", "Qwen"]
            assert dispatcher.stream_calls[0]["synthetic"] is True
            assert dispatcher.stream_calls[1]["synthetic"] is True
            assert dispatcher.stream_calls[2]["synthetic"] is False
            assert dispatcher.stream_calls[0]["agent_override"]["guided_json"]["title"] == "TaskGraph"
            assert dispatcher.stream_calls[1]["agent_override"]["guided_json"]["title"] == "TaskPlan"
            worker_prompt = "\n".join(message["content"] for message in dispatcher.stream_calls[2]["history"])
            assert "answer" in worker_prompt
            assert "answer directly" in worker_prompt
            assert '"strategy"' not in worker_prompt
            assert _payload_kinds(manager.payloads) == ["note", "task_plan", "note", "task_plan", "task_plan", "note"]
            assert _task_plan_statuses(manager.payloads) == ["pending", "running", "ok"]
            assert len(set(_task_plan_message_ids(manager.payloads))) == 1
            notes = _note_contents(manager.payloads)
            assert notes[0].startswith("PM 分析：")
            assert "Qwen" in notes[0]
            assert notes[-1].startswith("PM 总结：")
            assert "完成 1 / 失败 0 / 受阻 0" in notes[-1]
            assert "worker done" not in notes[-1]
            summary = next(payload["meta"] for payload in manager.payloads if (payload.get("meta") or {}).get("subtype") == "summary")
            assert summary["total_tasks"] == 1
            assert summary["completion_rate"] == 100
            assert summary["duration_ms"] is not None
            assert "items" not in summary

        await _with_db(scenario)

    _run(run())


def test_single_empty_worker_reply_marks_task_failed(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=_compile_replies(worker_reply="", retry_reply=""))

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert _task_plan_statuses(manager.payloads) == ["pending", "running", "failed"]
            summary = next(payload["meta"] for payload in manager.payloads if (payload.get("meta") or {}).get("subtype") == "summary")
            assert summary["counts"]["failed"] == 1
            assert summary["completion_rate"] == 0
            failure = next(payload for payload in manager.payloads if (payload.get("meta") or {}).get("subtype") == "failure")
            assert "no content or artifact" in failure["content"]

        await _with_db(scenario)

    _run(run())


def test_single_empty_worker_reply_retries_and_recovers(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=_compile_replies(worker_reply="", retry_reply="worker done"))

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert _task_plan_statuses(manager.payloads) == ["pending", "running", "ok"]
            summary = next(payload["meta"] for payload in manager.payloads if (payload.get("meta") or {}).get("subtype") == "summary")
            assert summary["counts"]["failed"] == 0
            assert summary["completion_rate"] == 100
            worker_calls = [call for call in dispatcher.stream_calls if not call["synthetic"]]
            assert len(worker_calls) == 2
            assert worker_calls[0]["delete_empty_failure"] is True
            retry_prompt = "\n".join(message["content"] for message in worker_calls[1]["history"])
            assert "previous response for this subtask was empty" in retry_prompt
            deleted = [payload for payload in manager.payloads if payload.get("type") == "message_deleted"]
            assert len(deleted) == 1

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
            assert _payload_kinds(manager.payloads) == ["note", "task_plan", "note", "task_plan", "task_plan", "note"]
            assert _task_plan_statuses(manager.payloads) == ["pending", "running", "ok"]
            assert len(set(_task_plan_message_ids(manager.payloads))) == 1
            notes = _note_contents(manager.payloads)
            assert notes[0].startswith("PM 分析：")
            assert notes[-1].startswith("PM 总结：")

        await _with_db(scenario)

    _run(run())


def test_env_unset_defaults_to_pm_scheduler(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.delenv("AGENTHUB_USE_PM_SCHEDULER", raising=False)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=_compile_replies())

            await dispatcher._run_group_flow(session, [], "please answer this", db_session)

            assert dispatcher.legacy_calls == 0
            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Orchestrator", "Orchestrator", "Qwen"]
            assert _payload_kinds(manager.payloads) == ["note", "task_plan", "note", "task_plan", "task_plan", "note"]
            assert _task_plan_statuses(manager.payloads) == ["pending", "running", "ok"]
            assert len(set(_task_plan_message_ids(manager.payloads))) == 1
            notes = _note_contents(manager.payloads)
            assert notes[0].startswith("PM 分析：")
            assert notes[-1].startswith("PM 总结：")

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
            dispatcher = _Dispatcher(replies=_compile_replies())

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


def test_pm_pinned_context_survives_recent_window(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            history = [
                {
                    "id": 1,
                    "role": "assistant",
                    "content": "PINNED_MEMORY: product name is Atlas and the target file is atlas.md",
                    "sender": "Qwen",
                    "kind": "message",
                    "pinned": True,
                },
                {
                    "id": 2,
                    "role": "assistant",
                    "content": "STALE_UNPINNED_MEMORY should not survive compaction",
                    "sender": "BugWe",
                    "kind": "message",
                },
                *[
                    {
                        "id": 10 + index,
                        "role": "assistant",
                        "content": f"recent clue {index}",
                        "sender": "Qwen",
                        "kind": "message",
                    }
                    for index in range(6)
                ],
            ]
            dispatcher = _Dispatcher(replies=_compile_replies())

            await dispatcher._run_group_flow(session, history, "Use the pinned project context", db_session)

            planning_prompt = "\n".join(message["content"] for message in dispatcher.stream_calls[0]["history"])
            worker_prompt = "\n".join(message["content"] for message in dispatcher.stream_calls[2]["history"])

            assert "Pinned long-term context anchors:" in planning_prompt
            assert "PINNED_MEMORY: product name is Atlas" in planning_prompt
            assert "STALE_UNPINNED_MEMORY" not in planning_prompt
            assert "recent clue 5" in planning_prompt

            assert "[Pinned context]" in worker_prompt
            assert "[Recent context]" in worker_prompt
            assert "PINNED_MEMORY: product name is Atlas" in worker_prompt
            assert "STALE_UNPINNED_MEMORY" not in worker_prompt
            assert worker_prompt.count("PINNED_MEMORY") == 1

        await _with_db(scenario)

    _run(run())


def test_single_agent_uses_pins_from_other_tasks():
    async def run():
        async def scenario(db_session, session):
            first = ChatSession(name="Qwen task 1", type="single", agents=["Qwen"])
            second = ChatSession(name="Qwen task 2", type="single", agents=["Qwen"])
            other = ChatSession(name="BugWe task", type="single", agents=["BugWe"])
            db_session.add_all([first, second, other])
            await db_session.flush()
            db_session.add_all([
                ChatMessage(
                    session_id=first.id,
                    sender="User",
                    avatar="U",
                    content="PINNED_QWEN_MEMORY: release codename is Atlas",
                    is_user=True,
                    pinned=True,
                    pinned_at=datetime(2026, 6, 10, 10, 0, 0),
                ),
                ChatMessage(
                    session_id=other.id,
                    sender="User",
                    avatar="U",
                    content="PINNED_BUGWE_MEMORY: should not leak",
                    is_user=True,
                    pinned=True,
                    pinned_at=datetime(2026, 6, 10, 10, 1, 0),
                ),
                ChatMessage(
                    session_id=second.id,
                    sender="User",
                    avatar="U",
                    content="Use the remembered codename",
                    is_user=True,
                ),
            ])
            await db_session.commit()

            dispatcher = _Dispatcher(replies=["done"])
            await dispatcher.handle_message(second.id, "Use the remembered codename", db_session)

            prompt_text = "\n".join(message["content"] for message in dispatcher.stream_calls[0]["history"])
            assert "[Pinned context]" in prompt_text
            assert "PINNED_QWEN_MEMORY" in prompt_text
            assert "PINNED_BUGWE_MEMORY" not in prompt_text

        await _with_db(scenario)

    _run(run())


def test_pm_worker_receives_prior_artifact_context_for_followup(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            previous_artifact = {
                "id": "artifact-countdown",
                "type": "html",
                "title": "极简倒计时网页",
                "filename": "index.html",
                "code": "<h1>倒计时</h1><button>开始</button><button>暂停</button><button>重置</button>",
            }
            history = [
                {
                    "role": "user",
                    "content": "写一个极简的倒计时网页，用户输入秒数，点击开始后倒数到0，支持暂停和重置。",
                    "sender": "User",
                    "kind": "message",
                },
                {
                    "role": "assistant",
                    "content": content_with_artifact_context("已生成可预览产物。", previous_artifact),
                    "sender": "Qwen",
                    "kind": "message",
                },
            ]
            graph_json = (
                '{"version":1,"strategy":"single","goal":"为上一轮网页写介绍文档",'
                '"steps":[{"id":"t1","title":"撰写上一轮倒计时网页的介绍文档","kind":"write","depends_on":[],"done_when":"介绍文档完成"}]}'
            )
            plan_json = (
                '{"version":1,"strategy":"single","goal":"为上一轮网页写介绍文档",'
                '"tasks":[{"id":"t1","title":"撰写上一轮倒计时网页的介绍文档","assignee":"Qwen","depends_on":[],"done_when":"介绍文档完成"}]}'
            )
            dispatcher = _Dispatcher(replies=[graph_json, plan_json, "worker done"])

            await dispatcher._run_group_flow(session, history, "写一个介绍文档", db_session)

            worker_call = dispatcher.stream_calls[2]
            worker_prompt = "\n".join(message["content"] for message in worker_call["history"])
            assert worker_call["model_name"] == "Qwen"
            assert "[Relevant conversation context]" in worker_prompt
            assert "写一个极简的倒计时网页" in worker_prompt
            assert "极简倒计时网页" in worker_prompt
            assert "index.html" in worker_prompt
            assert "写一个介绍文档" not in worker_prompt

        await _with_db(scenario)

    _run(run())


def test_pm_planning_only_exposes_group_members(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            session.agents = ["Orchestrator", "Qwen"]
            dispatcher = _Dispatcher(replies=_compile_replies())

            await dispatcher._run_group_flow(session, [], "please write a short doc", db_session)

            compile_call, route_call = dispatcher.stream_calls[:2]
            prompt_text = "\n".join(message["content"] for message in compile_call["history"])
            system_prompt = route_call["agent_override"]["system_prompt"]
            assert "Claude" not in prompt_text
            assert "BugWe" not in prompt_text
            assert "Qwen" in system_prompt
            assert "Claude" not in system_prompt
            assert [call["model_name"] for call in dispatcher.stream_calls] == ["Orchestrator", "Orchestrator", "Qwen"]

        await _with_db(scenario)

    _run(run())


def test_pm_planning_prompt_includes_group_member_tags(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            session.agents = ["Orchestrator", "Qwen", "Codex"]
            db_session.add(
                AppSetting(
                    key="agent_overrides",
                    value={
                        "Qwen": {"tags": ["翻译", "中文对话"]},
                        "Codex": {"tags": ["代码审查", "安全审查"]},
                        "Claude": {"tags": ["方案设计"]},
                    },
                )
            )
            await db_session.flush()
            dispatcher = _Dispatcher(replies=_compile_replies())

            await dispatcher._run_group_flow(session, [], "translate this and review code", db_session)

            route_call = dispatcher.stream_calls[1]
            system_prompt = route_call["agent_override"]["system_prompt"]
            assert "- Qwen [tags: 翻译, 中文对话]" in system_prompt
            assert "- Codex [tags: 代码审查, 安全审查]" in system_prompt
            assert "Claude [tags:" not in system_prompt
            assert "whose tags best fit" in system_prompt

        await _with_db(scenario)

    _run(run())


def test_pm_compile_uses_task_graph_then_tag_router(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            session.agents = ["Orchestrator", "Qwen", "Codex"]
            db_session.add(
                AppSetting(
                    key="agent_overrides",
                    value={
                        "Qwen": {"tags": ["文案写作", "中文对话"]},
                        "Codex": {"tags": ["代码审查", "安全审查"]},
                    },
                )
            )
            await db_session.flush()
            graph_json = (
                '{"version":1,"strategy":"plan","goal":"完成代码任务",'
                '"steps":['
                '{"id":"t1","title":"补充单元测试代码","kind":"produce","depends_on":[],"done_when":"测试代码完成"},'
                '{"id":"t2","title":"安全审查","kind":"review","depends_on":["t1"],"done_when":"给出安全审查意见"}'
                ']}'
            )
            routed_plan_json = (
                '{"version":1,"strategy":"plan","goal":"完成代码任务",'
                '"tasks":['
                '{"id":"t1","title":"补充单元测试代码","assignee":"Qwen","depends_on":[],"done_when":"测试代码完成"},'
                '{"id":"t2","title":"安全审查","assignee":"Codex","depends_on":["t1"],"done_when":"给出安全审查意见"}'
                ']}'
            )
            dispatcher = _Dispatcher(replies=[graph_json, routed_plan_json])

            await dispatcher._run_group_flow(session, [], "补充单元测试，然后安全审查", db_session)

            compile_call, route_call = dispatcher.stream_calls[:2]
            assert compile_call["model_name"] == "Orchestrator"
            assert compile_call["agent_override"]["guided_json"]["title"] == "TaskGraph"
            assert "Do not assign agents" in compile_call["agent_override"]["system_prompt"]
            assert "Qwen [tags:" not in "\n".join(message["content"] for message in compile_call["history"])
            assert route_call["agent_override"]["guided_json"]["title"] == "TaskPlan"
            assert "Current group member profiles" in route_call["agent_override"]["system_prompt"]
            assert "Qwen [tags:" in route_call["agent_override"]["system_prompt"]
            plan = dispatcher.scheduler_runs[0]
            assert [(task.id, task.assignee, task.depends_on) for task in plan.tasks] == [
                ("t1", "Qwen", []),
                ("t2", "Codex", ["t1"]),
            ]

        await _with_db(scenario)

    _run(run())


def test_pm_router_shape_drift_falls_back_to_local_tag_routing(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            session.agents = ["Orchestrator", "Qwen", "Codex"]
            db_session.add(
                AppSetting(
                    key="agent_overrides",
                    value={
                        "Qwen": {"tags": ["中文对话"]},
                        "Codex": {"tags": ["代码审查", "安全审查"]},
                    },
                )
            )
            await db_session.flush()
            graph_json = (
                '{"version":1,"strategy":"plan","goal":"完成代码任务",'
                '"steps":['
                '{"id":"t1","title":"补充单元测试代码","kind":"produce","depends_on":[],"done_when":"测试代码完成"},'
                '{"id":"t2","title":"安全审查","kind":"review","depends_on":["t1"],"done_when":"给出安全审查意见"}'
                ']}'
            )
            drift_plan_json = (
                '{"version":1,"strategy":"plan","goal":"完成代码任务",'
                '"tasks":['
                '{"id":"t1","title":"改写了标题","assignee":"Qwen","depends_on":[],"done_when":"测试代码完成"},'
                '{"id":"t2","title":"安全审查","assignee":"Qwen","depends_on":[],"done_when":"给出安全审查意见"}'
                ']}'
            )
            dispatcher = _Dispatcher(replies=[graph_json, drift_plan_json])

            await dispatcher._run_group_flow(session, [], "补充单元测试，然后安全审查", db_session)

            plan = dispatcher.scheduler_runs[0]
            assert [task.title for task in plan.tasks] == ["补充单元测试代码", "安全审查"]
            assert plan.tasks[1].depends_on == ["t1"]
            assert plan.tasks[1].assignee == "Codex"

        await _with_db(scenario)

    _run(run())


def test_pm_rejects_out_of_group_assignee(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            session.agents = ["Orchestrator", "Qwen"]
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=[GRAPH_SINGLE, OUT_OF_GROUP_PLAN])

            await dispatcher._run_group_flow(session, [], "please write a short doc", db_session)

            assert dispatcher.legacy_calls == 1
            assert not any(call["model_name"] == "Claude" for call in dispatcher.stream_calls)
            assert any(payload.get("kind") == "fallback" and "Unknown assignee" in payload.get("content", "") for payload in manager.payloads)

        await _with_db(scenario)

    _run(run())


def test_available_agent_profiles_filter_group_members_and_validate_names(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            session.agents = ["Orchestrator", "Qwen"]
            db_session.add(
                AppSetting(
                    key="agent_overrides",
                    value={
                        "Qwen": {"tags": ["翻译", "中文对话"]},
                        "Codex": {"tags": ["代码审查"]},
                    },
                )
            )
            await db_session.flush()
            dispatcher = _Dispatcher()

            profiles = await dispatcher._available_agent_profiles(db_session, session)
            names = await dispatcher._available_agent_names(db_session, session)

            assert profiles == [
                {
                    "name": "Qwen",
                    "tags": ["翻译", "中文对话"],
                    "description": "通义千问 Qwen，中文理解、翻译与日常对话",
                }
            ]
            assert names == {"Qwen"}

        await _with_db(scenario)

    _run(run())


def test_simple_greeting_uses_group_member_not_global_default(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            session.agents = ["Orchestrator", "BugWe"]
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=["worker done"])

            await dispatcher._run_group_flow(session, [], "你好", db_session)

            assert [call["model_name"] for call in dispatcher.stream_calls] == ["BugWe"]
            plan = _first_task_plan_payload(manager.payloads)
            assert plan["tasks"][0]["assignee"] == "BugWe"
            assert plan["tasks"][0]["title"] == "回应用户问候"
            assert plan["tasks"][0]["done_when"] == "用户收到简洁友好的回复。"
            assert "Qwen" not in json.dumps(plan, ensure_ascii=False)

        await _with_db(scenario)

    _run(run())


def test_plan_runs_scheduler(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=[GRAPH_PLAN, PLAN_PLAN])

            await dispatcher._run_group_flow(session, [], "build this", db_session)

            assert len(dispatcher.scheduler_runs) == 1
            assert dispatcher.scheduler_runs[0].strategy.value == "plan"
            assert dispatcher.scheduler_runs[0].tasks[0].assignee == "Qwen"
            assert _task_plan_statuses(manager.payloads) == ["pending", "running", "ok"]
            assert len(set(_task_plan_message_ids(manager.payloads))) == 1

        await _with_db(scenario)

    _run(run())


def test_explicit_pipeline_single_is_rewritten_to_plan(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=_compile_replies(worker_reply=""))

            await dispatcher._run_group_flow(session, [], "设计积分系统表结构→写SQL→审查", db_session)

            assert len(dispatcher.scheduler_runs) == 1
            plan = dispatcher.scheduler_runs[0]
            assert plan.strategy.value == "plan"
            assert [task.id for task in plan.tasks] == ["t1", "t2", "t3"]
            assert plan.tasks[1].depends_on == ["t1"]
            assert plan.tasks[2].depends_on == ["t2"]
            assert plan.tasks[2].assignee != plan.tasks[0].assignee
            assert "审查" in plan.tasks[2].title
            assert all(any("\u4e00" <= char <= "\u9fff" for char in task.title) for task in plan.tasks)
            assert all(any("\u4e00" <= char <= "\u9fff" for char in task.done_when) for task in plan.tasks)
            assert _task_plan_statuses(manager.payloads) == ["pending", "running", "ok"]

        await _with_db(scenario)

    _run(run())


def test_review_pipeline_prefers_different_member_from_creator(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=_compile_replies(worker_reply=""))

            await dispatcher._run_group_flow(session, [], "write SQL -> review SQL", db_session)

            assert len(dispatcher.scheduler_runs) == 1
            plan = dispatcher.scheduler_runs[0]
            assert plan.strategy.value == "plan"
            assert plan.tasks[0].assignee == "Qwen"
            assert plan.tasks[1].assignee == "BugWe"
            assert plan.tasks[1].assignee != plan.tasks[0].assignee
            assert plan.tasks[1].depends_on == ["t1"]

        await _with_db(scenario)

    _run(run())


def test_parallel_request_single_is_rewritten_to_parallel_plan(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=_compile_replies(worker_reply=""))

            await dispatcher._run_group_flow(
                session,
                [],
                "下面这段支付下单接口代码，请同时做三件事：补充单元测试，做一次安全审查，评估架构与可扩展性，最后汇总成一份评审报告",
                db_session,
            )

            assert len(dispatcher.scheduler_runs) == 1
            plan = dispatcher.scheduler_runs[0]
            assert plan.strategy.value == "plan"
            assert len(plan.tasks) == 4
            assert plan.tasks[0].depends_on == []
            assert plan.tasks[1].depends_on == ["t1"]
            assert plan.tasks[2].depends_on == []
            assert plan.tasks[3].depends_on == ["t1", "t2", "t3"]
            assert len({task.assignee for task in plan.tasks[:3]}) >= 2
            assert any("安全审查" in task.title for task in plan.tasks)
            assert any("单元测试" in task.title for task in plan.tasks)
            assert any("架构" in task.title for task in plan.tasks)

        await _with_db(scenario)

    _run(run())


def test_parallel_perspective_request_single_is_rewritten_to_summary_plan(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            dispatcher = _Dispatcher(manager=_Manager(), replies=_compile_replies(worker_reply=""))

            await dispatcher._run_group_flow(
                session,
                [],
                "分别从产品体验、前端实现、后端接口三个角度评估 AgentHub 的消息 Pin 功能，最后给出优先级建议",
                db_session,
            )

            assert len(dispatcher.scheduler_runs) == 1
            plan = dispatcher.scheduler_runs[0]
            assert plan.strategy.value == "plan"
            assert len(plan.tasks) == 4
            assert [task.depends_on for task in plan.tasks[:3]] == [[], [], []]
            assert plan.tasks[3].depends_on == ["t1", "t2", "t3"]
            assert "产品体验" in plan.tasks[0].title
            assert "前端实现" in plan.tasks[1].title
            assert "后端接口" in plan.tasks[2].title
            assert "优先级建议" in plan.tasks[3].title

        await _with_db(scenario)

    _run(run())


def test_chinese_request_localizes_english_pm_plan(monkeypatch):
    async def run():
        async def scenario(db_session, session):
            monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "true")
            monkeypatch.setattr("backend.services.dispatcher.PMScheduler", _SchedulerStub)
            manager = _Manager()
            dispatcher = _Dispatcher(manager=manager, replies=[GRAPH_PLAN, PLAN_PLAN])

            await dispatcher._run_group_flow(session, [], "请写一份中文活动方案", db_session)

            plan_payload = _first_task_plan_payload(manager.payloads)
            assert plan_payload["goal"] == "请写一份中文活动方案"
            assert plan_payload["tasks"][0]["title"].startswith("处理任务：")
            assert plan_payload["tasks"][0]["done_when"].startswith("完成并给出中文结果：")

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
            dispatcher = _Dispatcher(manager=manager, replies=[GRAPH_PLAN, PLAN_PLAN])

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
            dispatcher = _Dispatcher(manager=manager, replies=[GRAPH_PLAN, PLAN_PLAN])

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

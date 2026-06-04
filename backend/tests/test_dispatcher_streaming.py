import asyncio

import backend.services.dispatcher as dispatcher_module
from backend.services.dispatcher import AgentDispatcher


class _Manager:
    def __init__(self):
        self.payloads = []

    async def broadcast_session(self, session_id, payload):
        self.payloads.append({"session_id": session_id, **payload})


class _FakeDbSession:
    def __init__(self):
        self._next_id = 1
        self._objects = []
        self.flushes = 0
        self.commits = 0

    def add(self, obj):
        self._objects.append(obj)

    async def flush(self):
        self.flushes += 1
        for obj in self._objects:
            if getattr(obj, "id", None) is None:
                obj.id = self._next_id
                self._next_id += 1

    async def commit(self):
        self.commits += 1


class _Session:
    id = 42

    def __init__(self):
        self.preview = ""
        self.last_active_at = None


def _run(coro):
    return asyncio.run(coro)


def test_stream_agent_reply_broadcasts_chunks_without_per_chunk_commits(monkeypatch):
    async def run():
        async def fake_stream(_messages, _agent):
            yield "hello"
            yield " world"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Codex",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Codex", "avatar": "C"},
        )

        assert db_session.commits == 2
        assert [payload["content"] for payload in manager.payloads] == ["", "hello", "hello world", "hello world"]
        assert [payload["streaming"] for payload in manager.payloads] == [True, True, True, False]

    _run(run())


def test_stream_agent_reply_checkpoints_long_stream(monkeypatch):
    async def run():
        async def fake_stream(_messages, _agent):
            yield "hello"
            yield " world"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        monkeypatch.setattr(dispatcher_module, "_STREAM_DB_CHECKPOINT_CHARS", 6)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Codex",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Codex", "avatar": "C"},
        )

        assert db_session.commits == 3
        assert [payload["content"] for payload in manager.payloads] == ["", "hello", "hello world", "hello world"]
        assert [payload["streaming"] for payload in manager.payloads] == [True, True, True, False]

    _run(run())


def test_stream_agent_reply_marks_provider_error_as_failed(monkeypatch):
    async def run():
        async def fake_stream(_messages, _agent):
            yield "[qwen3,6 OpenAI-compatible API 错误: Error code: 400 - BadRequestError]"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="qwen3,6",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "qwen3,6", "avatar": "Q", "provider": "openai_compatible"},
        )

        assert state.failed is True
        assert "BadRequestError" in state.error
        assert manager.payloads[-1]["task_status"]["kind"] == "agent_error"
        assert manager.payloads[-1]["task_status"]["steps"][0]["status"] == "failed"

    _run(run())


def test_openai_compatible_agents_do_not_receive_native_tools_by_default(monkeypatch):
    async def run():
        seen_agent = {}

        async def fake_stream(_messages, agent):
            seen_agent.update(agent)
            yield "hello"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        monkeypatch.setattr(dispatcher_module, "_OPENAI_COMPAT_NATIVE_TOOLS", False)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="qwen3,6",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "qwen3,6", "avatar": "Q", "provider": "openai_compatible"},
        )

        assert "tools" not in seen_agent

    _run(run())

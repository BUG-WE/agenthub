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
    id = 77

    def __init__(self):
        self.preview = ""
        self.last_active_at = None


def _run(coro):
    return asyncio.run(coro)


def test_dispatcher_executes_tool_call_fence(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield '```agenthub-tool-call\n{"tool":"artifact.write","arguments":{"type":"html","title":"Preview","filename":"index.html","content":"<h1>Hello</h1>"}}\n```'
            else:
                raise AssertionError("artifact-producing tools should finalize without a second model round")

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Qwen",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Qwen", "avatar": "Q"},
        )

        assert state.content == ""
        assert state.artifact["type"] == "html"
        assert state.artifact["filename"] == "index.html"
        progress_message = next(
            payload for payload in manager.payloads
            if (payload.get("task_status") or {}).get("kind") == "artifact_generation"
        )
        assert progress_message["task_status"]["artifactType"] == "html"
        assert progress_message["task_status"]["filename"] == "index.html"
        event_types = [payload.get("type") for payload in manager.payloads]
        assert "tool_call_started" in event_types
        assert "tool_call_completed" in event_types
        started_event = next(payload for payload in manager.payloads if payload.get("type") == "tool_call_started")
        assert started_event["tool_call"]["started_at"]
        final_message = manager.payloads[-1]
        assert final_message["streaming"] is False
        assert final_message["meta"]["tool_calls"][0]["name"] == "artifact.write"
        assert final_message["meta"]["tool_calls"][0]["status"] == "completed"

    _run(run())


def test_dispatcher_aliases_artifact_create_tool_call(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield '```agenthub-tool-call\n{"tool":"artifact.create","arguments":{"type":"code","title":"Calc","filename":"calculator.py","content":"def add(a, b):\\n    return a + b\\n"}}\n```'
            else:
                raise AssertionError("artifact-producing tools should finalize without a second model round")

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Qwen",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Qwen", "avatar": "Q"},
        )

        assert state.failed is False
        assert state.artifact["filename"] == "calculator.py"
        assert calls == 1
        final_message = manager.payloads[-1]
        assert final_message["streaming"] is False
        assert final_message["meta"]["tool_calls"][0]["name"] == "artifact.write"
        assert final_message["meta"]["tool_calls"][0]["status"] == "completed"

    _run(run())


def test_dispatcher_allows_retry_after_tool_validation_failure(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield '```agenthub-tool-call\n{"tool":"artifact.write","arguments":{"type":"code","filename":"calculator.py","content":""}}\n```'
            elif calls == 2:
                assert "artifact content required" in "\n".join(message["content"] for message in _messages)
                yield '```agenthub-tool-call\n{"tool":"artifact.write","arguments":{"type":"code","filename":"calculator.py","content":"def add(a, b):\\n    return a + b\\n"}}\n```'
            else:
                yield "Done."

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Qwen",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Qwen", "avatar": "Q"},
        )

        assert state.failed is False
        assert state.artifact["filename"] == "calculator.py"
        assert state.artifact["code"].strip()
        assert state.artifact["additions"] == 2
        event_types = [payload.get("type") for payload in manager.payloads]
        assert event_types.count("tool_call_failed") == 1
        assert event_types.count("tool_call_completed") == 1

    _run(run())


def test_dispatcher_marks_unknown_tool_as_failed(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield '```agenthub-tool-call\n{"tool":"missing.tool","arguments":{}}\n```'
            else:
                yield "I could not run the tool."

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Qwen",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Qwen", "avatar": "Q"},
        )

        assert state.failed is True
        assert state.error == "unknown tool: missing.tool"
        assert state.task_status["kind"] == "agent_error"
        event_types = [payload.get("type") for payload in manager.payloads]
        assert "tool_call_failed" in event_types
        final_message = manager.payloads[-1]
        assert final_message["meta"]["tool_calls"][0]["name"] == "missing.tool"
        assert final_message["meta"]["tool_calls"][0]["status"] == "failed"

    _run(run())

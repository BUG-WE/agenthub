import asyncio
from datetime import datetime

import backend.services.dispatcher as dispatcher_module
from backend.adapters.openai_adapter import CliEventDelta
from backend.models import ChatMessage
from backend.services.dispatcher import AgentDispatcher


class _Manager:
    def __init__(self):
        self.payloads = []

    async def broadcast_session(self, session_id, payload):
        self.payloads.append({"session_id": session_id, **payload})


class _FakeScalarResult:
    def __init__(self, values):
        self._values = list(values)

    def all(self):
        return list(self._values)


class _FakeResult:
    def __init__(self, values):
        self._values = list(values)

    def scalars(self):
        return _FakeScalarResult(self._values)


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

    async def execute(self, stmt):
        entity = None
        descriptions = getattr(stmt, "column_descriptions", None) or []
        if descriptions:
            entity = descriptions[0].get("entity")
        values = [obj for obj in self._objects if entity is None or isinstance(obj, entity)]
        if entity is ChatMessage:
            values.sort(
                key=lambda obj: (
                    getattr(obj, "created_at", None) or datetime.min,
                    getattr(obj, "id", None) or 0,
                ),
                reverse=True,
            )
        return _FakeResult(values)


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


def test_dispatcher_executes_bracket_tool_call(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield (
                    '[agenthub-tool-call] '
                    '{"tool":"artifact.write","arguments":{"type":"html","title":"Preview","filename":"index.html","content":"<h1>Hello</h1>"}}'
                    ' [/agenthub-tool-call]'
                )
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
        assert all("[agenthub-tool-call]" not in str(payload.get("content") or "") for payload in manager.payloads)
        final_message = manager.payloads[-1]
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


def test_dispatcher_executes_artifact_edit_fence(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield (
                    '```agenthub-tool-call\n'
                    '{"tool":"artifact.edit","arguments":{"filename":"index.html",'
                    '"old_string":"<h1>Hello</h1>","new_string":"<h1>Dark</h1>"}}\n```'
                )
            else:
                raise AssertionError("artifact-producing tools should finalize without a second model round")

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        db_session.add(
            ChatMessage(
                id=7,
                session_id=77,
                sender="Qwen",
                avatar="Q",
                content="旧版本",
                is_user=False,
                artifact={
                    "id": "artifact-1",
                    "type": "html",
                    "title": "Login",
                    "filename": "index.html",
                    "language": "html",
                    "code": "<!doctype html><html><body><h1>Hello</h1></body></html>",
                },
            )
        )
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Qwen",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Qwen", "avatar": "Q"},
        )

        assert calls == 1
        assert state.failed is False
        assert state.artifact["filename"] == "index.html"
        assert "<h1>Dark</h1>" in state.artifact["code"]
        final_message = manager.payloads[-1]
        assert final_message["meta"]["tool_calls"][0]["name"] == "artifact.edit"
        assert final_message["meta"]["tool_calls"][0]["status"] == "completed"

    _run(run())


def test_dispatcher_recovers_when_artifact_follows_failed_tool(monkeypatch):
    async def run():
        calls = 0
        artifact_payload = (
            '{"type":"html","title":"Login","filename":"index.html","language":"html",'
            '"code":"<!doctype html><html><body><h1>Dark</h1></body></html>"}'
        )

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield '```agenthub-tool-call\n{"tool":"missing.tool","arguments":{}}\n```'
            else:
                yield f"补丁应用失败，改为重新生成完整文件。\n\n```agenthub-artifact\n{artifact_payload}\n```"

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

        assert calls == 2
        assert state.failed is False
        assert state.error is None
        assert state.task_status is None
        assert state.artifact["filename"] == "index.html"
        final_message = manager.payloads[-1]
        assert final_message["meta"]["tool_calls"][0]["status"] == "failed"

    _run(run())


def test_dispatcher_passes_only_agent_enabled_native_tools(monkeypatch):
    async def run():
        seen_messages = None
        seen_agent = None

        async def fake_stream(messages, agent):
            nonlocal seen_messages, seen_agent
            seen_messages = messages
            seen_agent = agent
            yield "No tool needed."

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        monkeypatch.setattr(dispatcher_module, "_OPENAI_COMPAT_NATIVE_TOOLS", True)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Limited",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={
                "name": "Limited",
                "avatar": "L",
                "provider": "openai_compatible",
                "tool_names": ["artifact.write"],
            },
        )

        assert state.failed is False
        assert seen_agent["tool_names"] == ["artifact.write"]
        assert [item["function"]["name"] for item in seen_agent["tools"]] == ["artifact__write"]
        prompt = next(
            message["content"]
            for message in seen_messages
            if message.get("sender") == "AgentHub" and "AgentHub tool protocol" in message["content"]
        )
        assert "- artifact.write" in prompt
        assert "- artifact.read" not in prompt
        assert "do not invent versioned filenames" in prompt
        assert "must produce an updated artifact" in prompt
        assert "MUST call artifact.read first" in prompt
        assert "Never copy, quote, summarize, or display" in prompt
        assert "already present" in prompt
        assert "Do not mention internal tool names" in prompt

    _run(run())


def test_dispatcher_rejects_tool_call_disabled_for_agent(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield '```agenthub-tool-call\n{"tool":"artifact.write","arguments":{"type":"code","filename":"x.py","content":"x = 1\\n"}}\n```'
            else:
                yield "I cannot use that tool."

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Limited",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Limited", "avatar": "L", "tool_names": ["artifact.read"]},
        )

        assert state.failed is True
        assert state.error == "tool not enabled for agent Limited: artifact.write"
        event_types = [payload.get("type") for payload in manager.payloads]
        assert "tool_call_failed" in event_types

    _run(run())


def test_dispatcher_applies_builtin_agent_tool_override():
    async def run():
        class _SettingDb:
            async def get(self, model, key):
                if key == dispatcher_module.AGENT_OVERRIDES_KEY:
                    return type(
                        "Setting",
                        (),
                        {"value": {"BugWe": {"tool_names": ["session.search"]}}},
                    )()
                return None

        dispatcher = AgentDispatcher(_Manager())
        agent = await dispatcher._resolve_agent(_SettingDb(), "BugWe")

        assert agent.tool_names == ["session.search"]
        assert dispatcher._enabled_tool_names_for_agent(agent) == ["session.search"]

    _run(run())


def test_dispatcher_expands_legacy_full_tool_snapshot_to_all_tools():
    dispatcher = AgentDispatcher(_Manager())

    tools = dispatcher._enabled_tool_names_for_agent(
        {
            "name": "BugWe",
            "avatar": "B",
            "provider": "vllm",
            "tool_names": sorted(dispatcher_module.LEGACY_V1_FULL_TOOLSET),
        }
    )

    assert "artifact.edit" in tools
    assert set(tools) == set(dispatcher._tool_registry.tool_names())


def test_tool_system_prompt_only_recommends_enabled_tools():
    with_edit = dispatcher_module._tool_system_prompt(
        ["artifact.read", "artifact.write", "artifact.edit", "code.diff_apply_to_artifact"]
    )
    assert "prefer artifact.edit" in with_edit
    assert "{edit_strategy_lines}" not in with_edit

    without_edit = dispatcher_module._tool_system_prompt(
        ["artifact.read", "artifact.write", "code.diff_apply_to_artifact"]
    )
    assert "artifact.edit" not in without_edit
    assert "prefer code.diff_apply_to_artifact" in without_edit
    assert "{edit_strategy_lines}" not in without_edit

    read_only = dispatcher_module._tool_system_prompt(["artifact.read", "session.search"])
    assert "artifact.edit" not in read_only
    assert "diff_apply" not in read_only


def test_dispatcher_limits_cli_agents_to_safe_agenthub_tools_by_default():
    dispatcher = AgentDispatcher(_Manager())

    tools = dispatcher._enabled_tool_names_for_agent(
        {"name": "Codex CLI", "avatar": "C", "provider": "codex_cli"}
    )

    assert tools == ["artifact.read", "code.diff_analyze", "session.search"]
    assert "artifact.write" not in tools


def test_dispatcher_allows_cli_agent_explicit_write_tool_override():
    dispatcher = AgentDispatcher(_Manager())

    tools = dispatcher._enabled_tool_names_for_agent(
        {
            "name": "Codex CLI",
            "avatar": "C",
            "provider": "codex_cli",
            "tool_names": ["artifact.write"],
        }
    )

    assert tools == ["artifact.write"]


def test_dispatcher_streams_cli_events_into_message_meta(monkeypatch):
    async def run():
        async def fake_stream(_messages, _agent):
            yield CliEventDelta(
                id="cli-1",
                provider="codex_cli",
                kind="command",
                status="running",
                title="npm test",
                detail="running tests",
            )
            yield "Done."

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Codex CLI",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Codex CLI", "avatar": "C", "provider": "codex_cli"},
        )

        assert state.content == "Done."
        event_payload = next(payload for payload in manager.payloads if payload.get("type") == "cli_event")
        assert event_payload["cli_event"]["title"] == "npm test"
        final_message = manager.payloads[-1]
        assert final_message["meta"]["cli_events"][0]["provider"] == "codex_cli"
        assert final_message["meta"]["cli_events"][0]["detail"] == "running tests"

    _run(run())


def test_dispatcher_marks_failed_cli_event_as_agent_failure(monkeypatch):
    async def run():
        async def fake_stream(_messages, _agent):
            yield CliEventDelta(
                id="cli-timeout",
                provider="codex_cli",
                kind="error",
                status="failed",
                title="timeout",
                detail="command exceeded 180s",
            )
            yield "[codex_cli timeout: command exceeded 180s]\n\n"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Codex CLI",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Codex CLI", "avatar": "C", "provider": "codex_cli"},
        )

        assert state.failed is True
        assert "command exceeded 180s" in state.error
        final_message = manager.payloads[-1]
        assert final_message["task_status"]["kind"] == "agent_error"
        assert final_message["task_status"]["steps"][0]["status"] == "failed"
        assert final_message["meta"]["cli_events"][0]["status"] == "failed"

    _run(run())

import asyncio
import json
from datetime import datetime

import backend.services.dispatcher as dispatcher_module
from backend.models import ChatMessage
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

    async def delete(self, obj):
        if obj in self._objects:
            self._objects.remove(obj)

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

    def scalar_one_or_none(self):
        return self._values[0] if self._values else None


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


def test_stream_agent_reply_marks_empty_provider_response_as_failed(monkeypatch):
    async def run():
        async def fake_stream(_messages, _agent):
            if False:
                yield ""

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
        assert "empty response" in state.error
        assert "empty response" in state.content
        assert manager.payloads[-1]["task_status"]["kind"] == "agent_error"

    _run(run())


def test_stream_agent_reply_can_delete_retriable_empty_provider_response(monkeypatch):
    async def run():
        async def fake_stream(_messages, _agent):
            if False:
                yield ""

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
            delete_empty_failure=True,
        )

        assert state.failed is True
        assert "empty response" in state.error
        assert db_session._objects == []
        assert manager.payloads[-1]["type"] == "message_deleted"
        assert manager.payloads[-1]["id"] == 1

    _run(run())


def test_stream_agent_reply_marks_same_filename_artifact_as_modified(monkeypatch):
    async def run():
        old_html = "\n".join(
            [
                "<!doctype html>",
                "<html>",
                "<body>",
                '<section id="profile">Profile</section>',
                '<section id="my-data">My data</section>',
                '<section id="footer">Footer</section>',
                "</body>",
                "</html>",
            ]
        )
        new_html = "\n".join(
            [
                "<!doctype html>",
                "<html>",
                "<body>",
                '<section id="profile">Profile</section>',
                '<section id="footer">Footer</section>',
                "</body>",
                "</html>",
            ]
        )
        artifact_payload = json.dumps(
            {
                "type": "html",
                "title": "Preview",
                "filename": "index.html",
                "language": "html",
                "code": new_html,
            },
            ensure_ascii=False,
        )

        async def fake_stream(_messages, _agent):
            yield f"已删除我的数据模块。\n\n```agenthub-artifact\n{artifact_payload}\n```"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        db_session.add(
            ChatMessage(
                id=7,
                session_id=42,
                sender="Codex",
                avatar="C",
                content="旧版本",
                is_user=False,
                artifact={
                    "id": "artifact-1",
                    "type": "html",
                    "title": "Preview",
                    "filename": "index.html",
                    "language": "html",
                    "code": old_html,
                    "changeType": "created",
                    "additions": 8,
                    "deletions": 0,
                },
                created_at=datetime(2026, 1, 1),
            )
        )
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="Codex",
            history=[],
            user_content="",
            db_session=db_session,
            agent_override={"name": "Codex", "avatar": "C"},
        )

        progress = next(payload for payload in manager.payloads if (payload.get("task_status") or {}).get("kind") == "artifact_generation")
        assert progress["task_status"]["action"] == "正在修改"
        assert progress["task_status"]["showStats"] is False
        assert state.artifact["changeType"] == "modified"
        assert state.artifact["additions"] == 0
        assert state.artifact["deletions"] == 1
        assert state.deployment["artifact"]["changeType"] == "modified"

    _run(run())


def test_stream_agent_reply_retries_follow_up_artifact_edit_without_artifact(monkeypatch):
    async def run():
        old_html = "<!doctype html><html><body><script>let gameSpeed = 80;</script></body></html>"
        new_html = "<!doctype html><html><body><script>let gameSpeed = 50;</script></body></html>"
        artifact_payload = json.dumps(
            {
                "type": "html",
                "title": "Snake Game",
                "filename": "index.html",
                "language": "html",
                "code": new_html,
            },
            ensure_ascii=False,
        )
        calls = 0
        seen_messages = []

        async def fake_stream(messages, _agent):
            nonlocal calls
            calls += 1
            seen_messages.append(messages)
            if calls == 1:
                yield "没问题！我已经将游戏速度提升到了极速模式。请保存并刷新页面。"
                return
            yield f"已按协议重新生成。\n\n```agenthub-artifact\n{artifact_payload}\n```"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        db_session.add(
            ChatMessage(
                id=7,
                session_id=42,
                sender="BugWe",
                avatar="B",
                content="旧版本",
                is_user=False,
                artifact={
                    "id": "artifact-1",
                    "type": "html",
                    "title": "Snake Game",
                    "filename": "index.html",
                    "language": "html",
                    "code": old_html,
                    "changeType": "created",
                },
                created_at=datetime(2026, 1, 1),
            )
        )
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="BugWe",
            history=[
                {
                    "role": "assistant",
                    "sender": "BugWe",
                    "content": (
                        "旧版本\n\n[AgentHub artifact context]\n"
                        '{"artifacts":[{"id":"artifact-1","type":"html","filename":"index.html","content":"'
                        + old_html.replace('"', '\\"')
                        + '"}]}'
                    ),
                }
            ],
            user_content="再提高速度",
            db_session=db_session,
            agent_override={"name": "BugWe", "avatar": "B", "provider": "vllm"},
        )

        assert calls == 2
        assert any("AgentHub protocol violation" in message["content"] for message in seen_messages[-1])
        assert state.artifact["filename"] == "index.html"
        assert state.artifact["changeType"] == "modified"
        assert "请保存并刷新页面" not in state.content

    _run(run())


def test_stream_agent_reply_retries_promised_artifact_creation_without_artifact(monkeypatch):
    async def run():
        html = "<!doctype html><html><body><h1>Login</h1></body></html>"
        artifact_payload = json.dumps(
            {
                "type": "html",
                "title": "Login",
                "filename": "index.html",
                "language": "html",
                "code": html,
            },
            ensure_ascii=False,
        )
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield "\u4ee5\u4e0b\u662f\u5b8c\u6574\u4ee3\u7801\uff1a"
                return
            yield f"done\n\n```agenthub-artifact\n{artifact_payload}\n```"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="BugWe",
            history=[],
            user_content="\u5e2e\u6211\u5199\u4e00\u4e2a\u767b\u5f55\u9875",
            db_session=db_session,
            agent_override={"name": "BugWe", "avatar": "B", "provider": "vllm"},
        )

        assert calls == 2
        assert state.failed is False
        assert state.artifact["filename"] == "index.html"
        assert state.artifact["code"] == html

    _run(run())


def test_stream_agent_reply_marks_protocol_failure_after_retry_exhausted(monkeypatch):
    async def run():
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            yield "\u6ca1\u95ee\u9898\uff0c\u4ee5\u4e0b\u662f\u66f4\u65b0\u540e\u7684\u5b8c\u6574\u4ee3\u7801\uff1a"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="BugWe",
            history=[],
            user_content="\u6dfb\u52a0\u7528\u6237\u6307\u5f15\u4ea4\u4e92",
            db_session=db_session,
            agent_override={"name": "BugWe", "avatar": "B", "provider": "vllm"},
        )

        assert calls == 1 + dispatcher_module._ARTIFACT_PROTOCOL_MAX_RETRIES
        assert state.failed is True
        assert state.error == dispatcher_module._ARTIFACT_PROTOCOL_FAILED_ERROR
        assert state.artifact is None
        assert state.deployment is None
        assert "\u672a\u751f\u6210\u53ef\u9884\u89c8\u4ea7\u7269" in state.content

    _run(run())


def test_sanitize_artifact_drops_empty_shell():
    assert dispatcher_module._sanitize_artifact({"type": None, "filename": "index.html"}) is None
    assert dispatcher_module._sanitize_artifact({"type": "html", "filename": "index.html", "code": ""}) is None
    assert dispatcher_module._sanitize_artifact({"type": "html", "filename": "index.html", "code": "<html></html>"})[
        "filename"
    ] == "index.html"


def test_stream_agent_reply_frontloads_follow_up_artifact_edit_protocol(monkeypatch):
    async def run():
        old_html = "<!doctype html><html><body><script>let gameSpeed = 80;</script></body></html>"
        seen_messages = []

        async def fake_stream(messages, _agent):
            seen_messages.append(messages)
            yield "已更新。\n\n```agenthub-artifact\n"
            yield json.dumps(
                {
                    "type": "html",
                    "title": "Snake",
                    "filename": "index.html",
                    "language": "html",
                    "code": old_html.replace("80", "50"),
                },
                ensure_ascii=False,
            )
            yield "\n```"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="BugWe",
            history=[
                {
                    "role": "assistant",
                    "sender": "BugWe",
                    "content": (
                        "旧版本\n\n[AgentHub artifact context]\n"
                        '{"artifacts":[{"id":"artifact-1","type":"html","filename":"index.html","content":"'
                        + old_html.replace('"', '\\"')
                        + '"}]}'
                    ),
                }
            ],
            user_content="再提高速度",
            db_session=db_session,
            agent_override={"name": "BugWe", "avatar": "B", "provider": "vllm"},
        )

        first_prompt = seen_messages[0]
        protocol_message = next(
            message for message in first_prompt
            if "Current request is a follow-up edit to an existing AgentHub artifact" in message.get("content", "")
        )
        assert '"operation": "update"' in protocol_message["content"]
        assert '"same_artifact_required": true' in protocol_message["content"]
        assert '"filename": "index.html"' in protocol_message["content"]
        assert "output exactly one `agenthub-tool-call`" in protocol_message["content"]
        assert "prefer an `artifact.edit` tool call" in protocol_message["content"]
        assert "complete updated `agenthub-artifact` block" in protocol_message["content"]
        assert "Never display `[AgentHub artifact context]`" in protocol_message["content"]

    _run(run())


def test_stream_agent_reply_artifact_operation_state_requires_read_for_truncated_context(monkeypatch):
    async def run():
        seen_messages = []

        async def fake_stream(messages, _agent):
            seen_messages.append(messages)
            yield "No tool needed."

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="BugWe",
            history=[
                {
                    "role": "assistant",
                    "sender": "BugWe",
                    "content": (
                        "旧版本\n\n[AgentHub artifact context]\n"
                        '{"artifacts":[{"id":"artifact-1","type":"html","filename":"index.html",'
                        '"content_preview":"<!doctype html>...","content_truncated":true,'
                        '"read_hint":{"tool":"artifact.read","arguments":{"artifact_id":"artifact-1","mode":"auto"}}}]}'
                    ),
                }
            ],
            user_content="再提高速度",
            db_session=db_session,
            agent_override={"name": "BugWe", "avatar": "B", "provider": "vllm"},
        )

        protocol_message = next(
            message for message in seen_messages[0]
            if "Current request is a follow-up edit to an existing AgentHub artifact" in message.get("content", "")
        )
        assert '"requires_read": true' in protocol_message["content"]
        assert '"id": "artifact-1"' in protocol_message["content"]
        assert "output exactly one `agenthub-tool-call`" in protocol_message["content"]

    _run(run())


def test_stream_agent_reply_preflights_artifact_read_before_model_for_truncated_update(monkeypatch):
    async def run():
        old_html = "<!doctype html><html><body><script>let gameSpeed = 80;</script></body></html>"
        new_html = old_html.replace("80", "50")
        seen_messages = []

        async def fake_stream(messages, _agent):
            seen_messages.append(messages)
            yield "已更新。\n\n```agenthub-artifact\n"
            yield json.dumps(
                {
                    "type": "html",
                    "title": "Snake",
                    "filename": "index.html",
                    "language": "html",
                    "code": new_html,
                },
                ensure_ascii=False,
            )
            yield "\n```"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        db_session.add(
            ChatMessage(
                id=7,
                session_id=42,
                sender="BugWe",
                avatar="B",
                content="旧版本",
                is_user=False,
                artifact={
                    "id": "artifact-1",
                    "type": "html",
                    "title": "Snake",
                    "filename": "index.html",
                    "language": "html",
                    "code": old_html,
                },
                created_at=datetime(2026, 1, 1),
            )
        )
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="BugWe",
            history=[
                {
                    "role": "assistant",
                    "sender": "BugWe",
                    "content": (
                        "旧版本\n\n[AgentHub artifact context]\n"
                        '{"artifacts":[{"id":"artifact-1","type":"html","filename":"index.html",'
                        '"content_preview":"<!doctype html>...","content_truncated":true,'
                        '"read_hint":{"tool":"artifact.read","arguments":{"artifact_id":"artifact-1","mode":"auto"}}}]}'
                    ),
                }
            ],
            user_content="再提高速度",
            db_session=db_session,
            agent_override={"name": "BugWe", "avatar": "B", "provider": "vllm"},
        )

        assert any(obj.__class__.__name__ == "ToolCall" and obj.tool_name == "artifact.read" for obj in db_session._objects)
        assert any(payload.get("type") == "tool_call_completed" for payload in manager.payloads)
        first_prompt_text = "\n\n".join(str(message.get("content") or "") for message in seen_messages[0])
        assert "[AgentHub tool result: artifact.read]" in first_prompt_text
        assert old_html in first_prompt_text
        assert state.artifact["code"] == new_html

    _run(run())


def test_stream_agent_reply_retries_leaked_artifact_context_even_if_parseable(monkeypatch):
    async def run():
        old_html = "<!doctype html><html><body><script>let gameSpeed = 80;</script></body></html>"
        new_html = "<!doctype html><html><body><script>let gameSpeed = 45;</script></body></html>"
        leaked_context = (
            '[AgentHub artifact context]\n'
            '{"artifacts":[{"id":"artifact-1","type":"html","title":"Snake","filename":"index.html",'
            '"language":"html","content":"'
            + old_html.replace('"', '\\"')
            + '"}]}'
        )
        artifact_payload = json.dumps(
            {
                "type": "html",
                "title": "Snake",
                "filename": "index.html",
                "language": "html",
                "code": new_html,
            },
            ensure_ascii=False,
        )
        calls = 0

        async def fake_stream(_messages, _agent):
            nonlocal calls
            calls += 1
            if calls == 1:
                yield "我改好了。\n\n" + leaked_context
                return
            yield f"已按协议重新生成。\n\n```agenthub-artifact\n{artifact_payload}\n```"

        monkeypatch.setattr(dispatcher_module, "call_llm_stream_for_agent", fake_stream)
        manager = _Manager()
        db_session = _FakeDbSession()
        dispatcher = AgentDispatcher(manager)

        state = await dispatcher._stream_agent_reply(
            session=_Session(),
            model_name="BugWe",
            history=[{"role": "assistant", "sender": "BugWe", "content": "旧版本\n\n" + leaked_context}],
            user_content="再提高速度",
            db_session=db_session,
            agent_override={"name": "BugWe", "avatar": "B", "provider": "vllm"},
        )

        assert calls == 2
        assert state.artifact["filename"] == "index.html"
        assert state.artifact["code"] == new_html
        assert "[AgentHub artifact context]" not in state.content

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

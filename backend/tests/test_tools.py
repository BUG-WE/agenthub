import asyncio

from backend.models import ChatMessage
from backend.services.tools import ToolContext, ToolError, ToolExecutor, ToolInvocation, build_default_registry
from backend.services.tools.core import TOOL_MODEL_DATA_CHAR_LIMIT


class _Db:
    pass


class _ExecuteResult:
    def __init__(self, messages):
        self._messages = messages

    def scalars(self):
        return self

    def all(self):
        return self._messages


class _ArtifactDb:
    def __init__(self, messages):
        self.messages = messages

    async def get(self, _model, _message_id):
        return None

    async def execute(self, _stmt):
        return _ExecuteResult(self.messages)


def _run(coro):
    return asyncio.run(coro)


def _context():
    return ToolContext(session_id=1, message_id=1, agent="Qwen", db_session=_Db())


def test_default_registry_exposes_v1_tools():
    registry = build_default_registry()
    names = {tool.name for tool in registry.tools()}

    assert "artifact.read" in names
    assert "artifact.write" in names
    assert "artifact.edit" in names
    assert "code.diff_analyze" in names
    assert "code.diff_apply_to_artifact" in names
    assert "webpage.generate_or_repair_html" in names
    assert "document.create_docx" in names
    assert "presentation.create_pptx" in names
    assert "session.search" in names

    openai_names = {item["function"]["name"] for item in registry.openai_tools()}
    assert "artifact__write" in openai_names


def test_registry_filters_openai_tools_by_agent_tool_names():
    registry = build_default_registry()
    openai_names = {item["function"]["name"] for item in registry.openai_tools(["artifact.write", "session.search"])}

    assert openai_names == {"artifact__write", "session__search"}


def test_executor_rejects_tool_not_enabled_for_agent():
    async def run():
        registry = build_default_registry()
        executor = ToolExecutor(registry)

        try:
            await executor.execute(
                ToolContext(
                    session_id=1,
                    message_id=1,
                    agent="Limited",
                    db_session=_Db(),
                    allowed_tool_names={"artifact.read"},
                ),
                ToolInvocation(
                    id="t1",
                    name="artifact.write",
                    arguments={"type": "code", "filename": "x.py", "content": "x = 1\n"},
                ),
            )
        except ToolError as exc:
            assert "tool not enabled for agent Limited: artifact.write" in str(exc)
        else:
            raise AssertionError("disabled tool should be rejected")

    _run(run())


def test_diff_analyze_tool():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            _context(),
            ToolInvocation(
                id="t1",
                name="code.diff_analyze",
                arguments={"diff": "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new\n"},
            ),
        )

        assert result.ok
        assert result.data["additions"] == 1
        assert result.data["deletions"] == 1
        assert result.data["files"][0]["newPath"] == "app.py"

    _run(run())


def test_artifact_write_rejects_empty_code():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            _context(),
            ToolInvocation(
                id="t1",
                name="artifact.write",
                arguments={"type": "code", "filename": "calculator.py", "content": ""},
            ),
        )

        assert result.ok is False
        assert result.error == "artifact content required"
        assert result.artifact is None

    _run(run())


def test_artifact_write_uses_content_when_code_is_empty():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            _context(),
            ToolInvocation(
                id="t1",
                name="artifact.write",
                arguments={
                    "type": "code",
                    "filename": "calculator.py",
                    "language": "python",
                    "code": "",
                    "content": "def add(a, b):\n    return a + b\n",
                },
            ),
        )

        assert result.ok is True
        assert result.artifact["code"] == "def add(a, b):\n    return a + b\n"
        assert result.artifact["additions"] == 2

    _run(run())


def test_artifact_write_coerces_html_filename_to_preview_artifact():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            _context(),
            ToolInvocation(
                id="t1",
                name="artifact.write",
                arguments={
                    "type": "code",
                    "filename": "calculator.html",
                    "language": "html",
                    "content": "<!doctype html><html><body><button>+</button></body></html>",
                },
            ),
        )

        assert result.ok is True
        assert result.artifact["type"] == "html"
        assert result.artifact["filename"] == "calculator.html"
        assert result.deployment["inline"] is True
        assert result.deployment["artifactId"] == result.artifact["id"]

    _run(run())


def test_artifact_write_counts_delta_against_existing_filename():
    async def run():
        previous = ChatMessage(
            id=41,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="created",
            is_user=False,
            artifact={
                "id": "code-1",
                "type": "code",
                "filename": "calculator.py",
                "language": "python",
                "code": "def add(a, b):\n    return a + b\n",
            },
        )
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(session_id=1, message_id=99, agent="Qwen", db_session=_ArtifactDb([previous])),
            ToolInvocation(
                id="t1",
                name="artifact.write",
                arguments={
                    "type": "code",
                    "filename": "calculator.py",
                    "language": "python",
                    "content": (
                        "def add(a, b):\n"
                        "    return a + b\n"
                        "\n"
                        "def multiply(a, b):\n"
                        "    return a * b\n"
                    ),
                },
            ),
        )

        assert result.ok is True
        assert result.artifact["changeType"] == "modified"
        assert result.artifact["additions"] == 3
        assert result.artifact["deletions"] == 0

    _run(run())


def test_artifact_read_falls_back_when_message_id_is_zero():
    async def run():
        message = ChatMessage(
            id=42,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="created",
            is_user=False,
            artifact={
                "id": "code-1",
                "type": "code",
                "filename": "calculator.py",
                "language": "python",
                "code": "def add(a, b):\n    return a + b\n",
            },
        )
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(session_id=1, message_id=99, agent="Qwen", db_session=_ArtifactDb([message])),
            ToolInvocation(
                id="t1",
                name="artifact.read",
                arguments={"message_id": 0, "artifact_id": "code-1", "filename": "calculator.py"},
            ),
        )

        assert result.ok is True
        assert result.data["message_id"] == 42
        assert "def add" in result.data["content"]

    _run(run())


def test_artifact_read_prefers_exact_artifact_id_over_latest_filename():
    async def run():
        older = ChatMessage(
            id=42,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="old",
            is_user=False,
            artifact={
                "id": "code-old",
                "type": "code",
                "filename": "calculator.py",
                "language": "python",
                "code": "def add(a, b):\n    return a + b\n",
            },
        )
        newer = ChatMessage(
            id=43,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="new",
            is_user=False,
            artifact={
                "id": "code-new",
                "type": "code",
                "filename": "calculator.py",
                "language": "python",
                "code": "def multiply(a, b):\n    return a * b\n",
            },
        )
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(session_id=1, message_id=99, agent="Qwen", db_session=_ArtifactDb([newer, older])),
            ToolInvocation(
                id="t1",
                name="artifact.read",
                arguments={"artifact_id": "code-old", "filename": "calculator.py"},
            ),
        )

        assert result.ok is True
        assert result.data["id"] == "code-old"
        assert "def add" in result.data["content"]
        assert "def multiply" not in result.data["content"]

    _run(run())


def test_artifact_read_auto_truncates_for_short_context_models():
    async def run():
        large_code = "\n".join(f"line_{index} = {index}" for index in range(1, 4000))
        message = ChatMessage(
            id=50,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="large",
            is_user=False,
            artifact={
                "id": "code-large",
                "type": "code",
                "filename": "large.py",
                "language": "python",
                "code": large_code,
            },
        )
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(
                session_id=1,
                message_id=99,
                agent="Tiny",
                db_session=_ArtifactDb([message]),
                model_capabilities={"provider": "vllm", "context_window": 8000, "max_inline_chars": 4000},
            ),
            ToolInvocation(id="t1", name="artifact.read", arguments={"artifact_id": "code-large"}),
        )

        assert result.ok is True
        assert result.data["truncated"] is True
        assert result.data["content"].startswith("line_1")
        assert len(result.data["content"]) <= 4003
        assert result.data["next_cursor"].startswith("line:")
        assert result.data["summary"]["artifact_id"] == "code-large"

    _run(run())


def test_artifact_read_range_uses_cursor_for_followup_chunk():
    async def run():
        large_code = "\n".join(f"line_{index} = {index}" for index in range(1, 200))
        message = ChatMessage(
            id=51,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="large",
            is_user=False,
            artifact={
                "id": "code-large",
                "type": "code",
                "filename": "large.py",
                "language": "python",
                "code": large_code,
            },
        )
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(
                session_id=1,
                message_id=99,
                agent="Tiny",
                db_session=_ArtifactDb([message]),
                model_capabilities={"provider": "vllm", "context_window": 8000, "max_inline_chars": 1200},
            ),
            ToolInvocation(
                id="t1",
                name="artifact.read",
                arguments={"artifact_id": "code-large", "mode": "range", "cursor": "line:50", "end_line": 60},
            ),
        )

        assert result.ok is True
        assert result.data["range"] == {"start_line": 50, "end_line": 60}
        assert "line_50 = 50" in result.data["content"]
        assert "line_49 = 49" not in result.data["content"]
        assert result.data["next_cursor"] == "line:61"

    _run(run())


def test_artifact_read_full_can_be_requested_for_long_context_models():
    async def run():
        body = "\n".join(f"line_{index} = {index}" for index in range(1, 1200))
        message = ChatMessage(
            id=52,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="long",
            is_user=False,
            artifact={
                "id": "code-long",
                "type": "code",
                "filename": "long.py",
                "language": "python",
                "code": body,
            },
        )
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(
                session_id=1,
                message_id=99,
                agent="LongContext",
                db_session=_ArtifactDb([message]),
                model_capabilities={"provider": "openai", "model": "gpt-4.1", "context_window": 1_000_000, "max_inline_chars": 240_000},
            ),
            ToolInvocation(id="t1", name="artifact.read", arguments={"artifact_id": "code-long", "mode": "auto"}),
        )

        assert result.ok is True
        assert result.data["truncated"] is False
        assert "line_1199 = 1199" in result.data["content"]
        assert result.data["model_capabilities"]["context_window"] == 1_000_000

    _run(run())


def test_artifact_read_model_message_compacts_oversized_data():
    async def run():
        body = "\n".join(f"line_{index} = {index}" for index in range(1, 4000))
        message = ChatMessage(
            id=53,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="large",
            is_user=False,
            artifact={
                "id": "code-large",
                "type": "code",
                "filename": "large.py",
                "language": "python",
                "code": body,
            },
        )
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(
                session_id=1,
                message_id=99,
                agent="Tiny",
                db_session=_ArtifactDb([message]),
                model_capabilities={"provider": "openai_compatible", "context_window": 16_000, "max_inline_chars": 12_000},
            ),
            ToolInvocation(id="t1", name="artifact.read", arguments={"artifact_id": "code-large", "mode": "full"}),
        )

        model_message = result.to_model_message(ToolInvocation(id="t1", name="artifact.read"))

        assert len(model_message["content"]) < TOOL_MODEL_DATA_CHAR_LIMIT + 4000
        assert "model_data_truncated" in model_message["content"]
        assert "next_cursor" in model_message["content"] or "context_warning" in model_message["content"]

    _run(run())


def test_diff_apply_recovers_direct_file_content_for_create_misroute():
    async def run():
        registry = build_default_registry()
        executor = ToolExecutor(registry)
        result = await executor.execute(
            _context(),
            ToolInvocation(
                id="t1",
                name="code.diff_apply_to_artifact",
                arguments={
                    "target_filename": "calculator.py",
                    "diff": "def add(a, b):\n    return a + b\n\ndef subtract(a, b):\n    return a - b\n",
                },
            ),
        )

        assert result.ok
        assert result.data["status"] == "created_from_direct_content"
        assert result.artifact["type"] == "code"
        assert result.artifact["filename"] == "calculator.py"
        assert result.artifact["additions"] == 5
        assert "def subtract" in result.artifact["code"]

    _run(run())


def test_diff_apply_keeps_malformed_unified_diff_as_invalid():
    async def run():
        registry = build_default_registry()
        executor = ToolExecutor(registry)
        result = await executor.execute(
            _context(),
            ToolInvocation(
                id="t1",
                name="code.diff_apply_to_artifact",
                arguments={
                    "target_filename": "calculator.py",
                    "diff": "--- a/calculator.py\n+++ b/calculator.py\n+def add(a, b):\n+    return a + b\n",
                },
            ),
        )

        assert result.ok is False
        assert result.error == "invalid diff"
        assert result.artifact is None

    _run(run())


def _edit_target_message():
    return ChatMessage(
        id=61,
        session_id=1,
        sender="BugWe",
        avatar="B",
        content="登录页",
        is_user=False,
        artifact={
            "id": "artifact-1",
            "type": "html",
            "title": "Login",
            "filename": "index.html",
            "language": "html",
            "code": "<!doctype html>\n<html>\n<body>\n<h1>登录</h1>\n<p>color: #333;</p>\n<p>color: #333;</p>\n</body>\n</html>",
        },
    )


def test_artifact_edit_applies_unique_replacement():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(session_id=1, message_id=99, agent="BugWe", db_session=_ArtifactDb([_edit_target_message()])),
            ToolInvocation(
                id="t1",
                name="artifact.edit",
                arguments={"artifact_id": "artifact-1", "old_string": "<h1>登录</h1>", "new_string": "<h1>欢迎回来</h1>"},
            ),
        )

        assert result.ok is True
        assert result.data["replacements"] == 1
        assert result.artifact["filename"] == "index.html"
        assert result.artifact["changeType"] == "modified"
        assert "欢迎回来" in result.artifact["code"]
        assert result.artifact["additions"] == 1
        assert result.artifact["deletions"] == 1
        assert result.deployment is not None

    _run(run())


def test_artifact_edit_rejects_ambiguous_match_without_replace_all():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(session_id=1, message_id=99, agent="BugWe", db_session=_ArtifactDb([_edit_target_message()])),
            ToolInvocation(
                id="t1",
                name="artifact.edit",
                arguments={"artifact_id": "artifact-1", "old_string": "color: #333;", "new_string": "color: #e0e0e0;"},
            ),
        )

        assert result.ok is False
        assert result.error == "old_string not unique"
        assert result.artifact is None

    _run(run())


def test_artifact_edit_replace_all_and_multi_edits():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(session_id=1, message_id=99, agent="BugWe", db_session=_ArtifactDb([_edit_target_message()])),
            ToolInvocation(
                id="t1",
                name="artifact.edit",
                arguments={
                    "artifact_id": "artifact-1",
                    "edits": [
                        {"old_string": "color: #333;", "new_string": "color: #e0e0e0;", "replace_all": True},
                        {"old_string": "<h1>登录</h1>", "new_string": "<h1>夜间登录</h1>"},
                    ],
                },
            ),
        )

        assert result.ok is True
        assert result.data["replacements"] == 3
        assert result.artifact["code"].count("color: #e0e0e0;") == 2
        assert "夜间登录" in result.artifact["code"]

    _run(run())


def test_artifact_edit_reports_missing_old_string():
    async def run():
        registry = build_default_registry()
        result = await registry.call(
            ToolContext(session_id=1, message_id=99, agent="BugWe", db_session=_ArtifactDb([_edit_target_message()])),
            ToolInvocation(
                id="t1",
                name="artifact.edit",
                arguments={"artifact_id": "artifact-1", "old_string": "不存在的文本", "new_string": "x"},
            ),
        )

        assert result.ok is False
        assert result.error == "old_string not found"
        assert result.data["failedEditIndex"] == 0

    _run(run())


def test_docx_tool_generates_base64_artifact_without_dependency():
    async def run():
        registry = build_default_registry()
        executor = ToolExecutor(registry)
        result = await executor.execute(
            _context(),
            ToolInvocation(
                id="t1",
                name="document.create_docx",
                arguments={"title": "Spec", "markdown": "# Spec\n\nHello"},
            ),
        )

        assert result.ok
        assert result.artifact["filename"].endswith(".docx")
        assert result.artifact["encoding"] == "base64"
        assert result.artifact["content"]

    _run(run())


def test_pptx_tool_attaches_preview_status():
    async def run():
        registry = build_default_registry()
        executor = ToolExecutor(registry)
        result = await executor.execute(
            _context(),
            ToolInvocation(
                id="t1",
                name="presentation.create_pptx",
                arguments={
                    "title": "Demo",
                    "filename": "demo.pptx",
                    "slides": [{"title": "Intro", "bullets": ["One"]}],
                },
            ),
        )

        assert result.ok
        assert result.artifact["filename"] == "demo.pptx"
        assert result.artifact["encoding"] == "base64"
        assert result.artifact["preview"]["status"] in {"ready", "unavailable"}
        assert "preview" in result.data

    _run(run())

"""Tests for the OpenAI/Anthropic adapter continuation loop.

The adapter must transparently restart the stream when the provider truncates
with ``finish_reason == "length"`` (or Anthropic's ``stop_reason ==
"max_tokens"``) so artifact-heavy responses don't get cut mid-fence.
"""
from __future__ import annotations

import asyncio
import json
import io
import os
import subprocess
from dataclasses import dataclass
from typing import Any

import pytest

import backend.adapters.openai_adapter as adapter_module
from backend.adapters.openai_adapter import (
    AnthropicMessagesAdapter,
    CliEventDelta,
    CodexCliAdapter,
    OpenAICompatibleAdapter,
    _CONTINUE_USER_PROMPT,
    _agent_cli_command,
    _artifact_fence_from_cli_files,
    _cli_execution_prompt,
    _resolve_cli_workdir,
    _normalize_cli_json_event,
    _stream_cli_threaded,
)
from backend.services.artifacts import parse_agent_output


@dataclass
class _StubAgent:
    name: str = "Stub"
    api_base: str = "https://api.example.com"
    api_key: str = "key"
    model: str = "stub-model"
    system_prompt: str = ""


def test_agent_cli_command_reads_command_path_attribute():
    @dataclass
    class CliAgent:
        command_path: str = "C:/Tools/codex.exe"

    assert _agent_cli_command(CliAgent()) == "C:/Tools/codex.exe"


def test_agent_working_dir_defaults_to_project_workspace_for_missing_path():
    @dataclass
    class CliAgent:
        working_dir: str = "Z:/does/not/exist"

    assert _resolve_cli_workdir(CliAgent()).endswith(os.path.join("agenthub", "workspace"))


def test_agent_working_dir_reads_attribute(tmp_path):
    @dataclass
    class CliAgent:
        working_dir: str

    assert _resolve_cli_workdir(CliAgent(str(tmp_path))) == str(tmp_path)


def test_codex_cli_stream_uses_configured_workdir(monkeypatch, tmp_path):
    calls: list[dict[str, Any]] = []

    async def fake_stream_cli(args, **kwargs):
        calls.append({"args": args, **kwargs})
        yield "ok"

    monkeypatch.setattr(adapter_module, "_stream_cli", fake_stream_cli)

    class CliAgent:
        name = "Codex CLI"
        command_path = "codex"
        working_dir = str(tmp_path)
        system_prompt = ""

    async def collect():
        return [item async for item in CodexCliAdapter().stream([{"role": "user", "content": "hi"}], CliAgent())]

    assert asyncio.run(collect()) == ["ok"]
    assert calls
    assert calls[0]["cwd"] == str(tmp_path)
    assert "-C" in calls[0]["args"]
    assert calls[0]["args"][calls[0]["args"].index("-C") + 1] == str(tmp_path)
    assert "workspace-write" in calls[0]["args"]
    assert "AgentHub CLI execution contract" in calls[0]["input_text"]


def test_codex_cli_prompt_asks_for_real_workspace_files(tmp_path):
    class CliAgent:
        name = "Codex CLI"
        system_prompt = "You are helpful."

    prompt = _cli_execution_prompt([{"role": "user", "content": "make a webpage"}], CliAgent(), "codex_cli", str(tmp_path))

    assert str(tmp_path) in prompt
    assert "create or edit real files" in prompt
    assert "用户：make a webpage" in prompt


def test_codex_json_agent_message_normalizes_to_visible_text():
    content, event = _normalize_cli_json_event(
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}},
        provider="codex_cli",
        index=1,
    )

    assert content == "Done."
    assert event is None


def test_codex_json_command_execution_normalizes_to_cli_event():
    content, event = _normalize_cli_json_event(
        {
            "type": "item.completed",
            "item": {
                "id": "cmd-1",
                "type": "command_execution",
                "command": "npm test",
                "stdout": "2 passed",
                "status": "completed",
            },
        },
        provider="codex_cli",
        index=2,
    )

    assert content == ""
    assert isinstance(event, CliEventDelta)
    assert event.kind == "command"
    assert event.status == "completed"
    assert event.title == "npm test"
    assert event.detail == "2 passed"
    assert event.output == "2 passed"


def test_codex_json_lifecycle_events_are_hidden():
    for event_type in ("thread.started", "turn.started", "turn.completed"):
        content, event = _normalize_cli_json_event(
            {"type": event_type, "thread_id": "abc"},
            provider="codex_cli",
            index=1,
        )
        assert content == ""
        assert event is None


def test_codex_json_item_id_keeps_command_event_stable():
    _, started = _normalize_cli_json_event(
        {
            "type": "item.started",
            "item": {
                "id": "cmd-42",
                "type": "command_execution",
                "command": "rg --files",
            },
        },
        provider="codex_cli",
        index=1,
    )
    _, completed = _normalize_cli_json_event(
        {
            "type": "item.completed",
            "item": {
                "id": "cmd-42",
                "type": "command_execution",
                "command": "rg --files",
                "stdout": "src/App.jsx",
            },
        },
        provider="codex_cli",
        index=2,
    )

    assert isinstance(started, CliEventDelta)
    assert isinstance(completed, CliEventDelta)
    assert started.id == completed.id
    assert started.status == "running"
    assert completed.status == "completed"
    assert completed.output == "src/App.jsx"


def test_codex_json_msg_event_normalizes_to_cli_event():
    content, event = _normalize_cli_json_event(
        {
            "type": "exec_command_begin",
            "msg": {
                "type": "command_execution",
                "command": "python -m pytest",
                "stdout": "collecting...",
            },
        },
        provider="codex_cli",
        index=3,
    )

    assert content == ""
    assert isinstance(event, CliEventDelta)
    assert event.kind == "command"
    assert event.title == "python -m pytest"
    assert event.detail == "collecting..."


def test_threaded_cli_stream_parses_json_lines(monkeypatch):
    class FakePopen:
        def __init__(self, *_args, **_kwargs):
            self.stdout = io.BytesIO(
                b'{"type":"exec_command_begin","msg":{"type":"command_execution","command":"npm test","stdout":"running"}}\n'
                b'plain response\n'
            )
            self.stderr = io.BytesIO(b"")
            self.stdin = None

        def wait(self):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(subprocess, "Popen", FakePopen)

    async def collect():
        return [
            item
            async for item in _stream_cli_threaded(
                ["codex", "exec"],
                provider="codex_cli",
                timeout=5,
                input_bytes=None,
                env={},
            )
        ]

    items = asyncio.run(collect())

    assert any(isinstance(item, CliEventDelta) and item.kind == "command" and item.title == "npm test" for item in items)
    assert any(isinstance(item, CliEventDelta) and item.kind == "log" and item.detail == "plain response" for item in items)
    assert isinstance(items[-1], CliEventDelta)
    assert items[-1].status == "completed"


def test_threaded_cli_stream_emits_workspace_file_artifact(monkeypatch, tmp_path):
    class FakePopen:
        def __init__(self, *_args, **kwargs):
            self.cwd = kwargs["cwd"]
            self.stdout = io.BytesIO(b'{"type":"item.completed","item":{"type":"agent_message","text":"done"}}\n')
            self.stderr = io.BytesIO(b"")
            self.stdin = None

        def wait(self):
            (tmp_path / "index.html").write_text("<!doctype html><html><body>Hello</body></html>\n", encoding="utf-8")
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(subprocess, "Popen", FakePopen)

    async def collect():
        return [
            item
            async for item in _stream_cli_threaded(
                ["codex", "exec"],
                provider="codex_cli",
                timeout=5,
                input_bytes=None,
                env={},
                cwd=str(tmp_path),
            )
        ]

    items = asyncio.run(collect())

    file_events = [item for item in items if isinstance(item, CliEventDelta) and item.kind == "file"]
    assert file_events
    assert file_events[0].path == "index.html"
    assert file_events[0].data["changeType"] == "created"
    assert any(isinstance(item, str) and "agenthub-artifact" in item and "index.html" in item for item in items)


def test_threaded_cli_stream_reports_modified_file_delta(monkeypatch, tmp_path):
    target = tmp_path / "calc.py"
    target.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    class FakePopen:
        def __init__(self, *_args, **kwargs):
            self.cwd = kwargs["cwd"]
            self.stdout = io.BytesIO(b"")
            self.stderr = io.BytesIO(b"")
            self.stdin = None

        def wait(self):
            target.write_text("def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n", encoding="utf-8")
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(subprocess, "Popen", FakePopen)

    async def collect():
        return [
            item
            async for item in _stream_cli_threaded(
                ["codex", "exec"],
                provider="codex_cli",
                timeout=5,
                input_bytes=None,
                env={},
                cwd=str(tmp_path),
            )
        ]

    items = asyncio.run(collect())
    file_event = next(item for item in items if isinstance(item, CliEventDelta) and item.kind == "file")

    assert file_event.path == "calc.py"
    assert file_event.data["changeType"] == "modified"
    assert file_event.data["additions"] == 3
    assert file_event.data["deletions"] == 0


def test_threaded_cli_stream_keeps_final_artifact_after_progress_poll(monkeypatch, tmp_path):
    class SlowReader(io.BytesIO):
        def __init__(self):
            super().__init__(b"")
            self._done = False

        def readline(self, *args, **kwargs):
            if not self._done:
                self._done = True
                import time as _time
                (tmp_path / "live.html").write_text("<!doctype html><html><body>Live</body></html>\n", encoding="utf-8")
                _time.sleep(1.2)
            return b""

    class FakePopen:
        def __init__(self, *_args, **kwargs):
            self.cwd = kwargs["cwd"]
            self.stdout = SlowReader()
            self.stderr = io.BytesIO(b"")
            self.stdin = None

        def wait(self):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(subprocess, "Popen", FakePopen)

    async def collect():
        return [
            item
            async for item in _stream_cli_threaded(
                ["codex", "exec"],
                provider="codex_cli",
                timeout=5,
                input_bytes=None,
                env={},
                cwd=str(tmp_path),
            )
        ]

    items = asyncio.run(collect())
    file_events = [item for item in items if isinstance(item, CliEventDelta) and item.kind == "file" and item.path == "live.html"]

    assert any(item.status == "running" for item in file_events)
    assert any(item.status == "completed" for item in file_events)
    assert any(isinstance(item, str) and "agenthub-artifact" in item and "live.html" in item for item in items)


def test_artifact_fence_from_cli_files_adds_html_deployment():
    fence = _artifact_fence_from_cli_files([
        {
            "id": "cli-html",
            "type": "html",
            "title": "index.html",
            "filename": "index.html",
            "language": "html",
            "code": "<!doctype html><html></html>",
            "additions": 1,
            "deletions": 0,
        }
    ])

    assert "agenthub-artifact" in fence
    assert '"deployment"' in fence
    assert '"inline": true' in fence

    parsed = parse_agent_output(f"done{fence}")
    assert parsed.artifact["type"] == "html"
    assert parsed.artifact["filename"] == "index.html"
    assert parsed.deployment["status"] == "ready"


class _Delta:
    def __init__(self, content: str | None = None, reasoning: str | None = None):
        self.content = content
        self.reasoning_content = reasoning
        self.reasoning = None


class _Choice:
    def __init__(self, content: str | None = None, finish_reason: str | None = None):
        self.delta = _Delta(content=content)
        self.finish_reason = finish_reason


class _Chunk:
    def __init__(self, content: str | None = None, finish_reason: str | None = None):
        self.choices = [_Choice(content=content, finish_reason=finish_reason)]


class _FakeStream:
    """Async iterator over canned chunks."""

    def __init__(self, chunks: list[_Chunk]):
        self._chunks = list(chunks)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._chunks:
            raise StopAsyncIteration
        return self._chunks.pop(0)


class _FakeCompletions:
    def __init__(self, scripts: list[list[_Chunk]], calls: list[dict[str, Any]]):
        self._scripts = list(scripts)
        self._calls = calls

    async def create(self, **kwargs):  # noqa: D401 — mimics OpenAI SDK
        self._calls.append(kwargs)
        chunks = self._scripts.pop(0) if self._scripts else []
        return _FakeStream(chunks)


class _FakeChat:
    def __init__(self, completions: _FakeCompletions):
        self.completions = completions


class _FakeOpenAIClient:
    def __init__(self, *, scripts: list[list[_Chunk]], calls: list[dict[str, Any]], **_):
        self.chat = _FakeChat(_FakeCompletions(scripts, calls))


def _collect(adapter: OpenAICompatibleAdapter, messages: list[dict[str, Any]], agent: _StubAgent) -> str:
    async def run():
        out = ""
        async for piece in adapter.stream(messages, agent):
            out += piece
        return out

    return asyncio.run(run())


def test_openai_adapter_omits_max_tokens_by_default(monkeypatch):
    """Without env override the OpenAI payload should NOT include max_tokens."""
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", None)
    calls: list[dict[str, Any]] = []
    scripts = [[_Chunk(content="ok", finish_reason="stop")]]
    monkeypatch.setattr(
        adapter_module,
        "AsyncOpenAI",
        lambda **kw: _FakeOpenAIClient(scripts=scripts, calls=calls, **kw),
    )

    adapter = OpenAICompatibleAdapter(
        provider="vllm",
        label="Test",
        api_base="https://api.example.com",
        api_key="k",
        model="m",
        require_api_key=False,
    )
    text = _collect(adapter, [{"role": "user", "content": "hi"}], _StubAgent())
    assert text == "ok"
    assert len(calls) == 1
    assert "max_tokens" not in calls[0]


def test_openai_adapter_uses_env_max_tokens_when_set(monkeypatch):
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", 4096)
    calls: list[dict[str, Any]] = []
    scripts = [[_Chunk(content="ok", finish_reason="stop")]]
    monkeypatch.setattr(
        adapter_module,
        "AsyncOpenAI",
        lambda **kw: _FakeOpenAIClient(scripts=scripts, calls=calls, **kw),
    )

    adapter = OpenAICompatibleAdapter(
        provider="vllm",
        label="Test",
        api_base="https://api.example.com",
        api_key="k",
        model="m",
        require_api_key=False,
    )
    _collect(adapter, [{"role": "user", "content": "hi"}], _StubAgent())
    assert calls[0]["max_tokens"] == 4096


def test_openai_adapter_continues_on_length_truncation(monkeypatch):
    """A finish_reason=length response should trigger a follow-up call."""
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", None)
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_CONTINUATION_ROUNDS", 3)

    calls: list[dict[str, Any]] = []
    scripts = [
        # First call: model truncates mid-output.
        [
            _Chunk(content="part one "),
            _Chunk(content=None, finish_reason="length"),
        ],
        # Second call: model continues and finishes normally.
        [
            _Chunk(content="part two"),
            _Chunk(content=None, finish_reason="stop"),
        ],
    ]
    monkeypatch.setattr(
        adapter_module,
        "AsyncOpenAI",
        lambda **kw: _FakeOpenAIClient(scripts=scripts, calls=calls, **kw),
    )

    adapter = OpenAICompatibleAdapter(
        provider="vllm",
        label="Test",
        api_base="https://api.example.com",
        api_key="k",
        model="m",
        require_api_key=False,
    )
    text = _collect(adapter, [{"role": "user", "content": "hi"}], _StubAgent())

    # Visible output is the concatenation of both rounds.
    assert text == "part one part two"
    assert len(calls) == 2
    # The second call must include the partial assistant reply + continue prompt
    # so the model can resume seamlessly.
    second_msgs = calls[1]["messages"]
    assert any(m.get("role") == "assistant" and "part one" in m.get("content", "") for m in second_msgs)
    assert any(m.get("role") == "user" and m.get("content") == _CONTINUE_USER_PROMPT for m in second_msgs)


def test_openai_adapter_continuation_bounded_by_max_rounds(monkeypatch):
    """If finish_reason stays 'length' forever, we still stop after N rounds."""
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", None)
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_CONTINUATION_ROUNDS", 2)

    calls: list[dict[str, Any]] = []

    # Every round truncates — provide enough scripts to cover the cap + 1.
    def make_round(label: str) -> list[_Chunk]:
        return [
            _Chunk(content=label),
            _Chunk(content=None, finish_reason="length"),
        ]

    scripts = [make_round("a"), make_round("b"), make_round("c")]
    monkeypatch.setattr(
        adapter_module,
        "AsyncOpenAI",
        lambda **kw: _FakeOpenAIClient(scripts=scripts, calls=calls, **kw),
    )

    adapter = OpenAICompatibleAdapter(
        provider="vllm",
        label="Test",
        api_base="https://api.example.com",
        api_key="k",
        model="m",
        require_api_key=False,
    )
    text = _collect(adapter, [{"role": "user", "content": "hi"}], _StubAgent())

    # 1 initial + 2 continuations = 3 calls; loop must stop after that.
    assert len(calls) == 3
    assert "[输出被截断" in text


def test_openai_adapter_does_not_continue_when_finish_is_stop(monkeypatch):
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", None)
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_CONTINUATION_ROUNDS", 3)

    calls: list[dict[str, Any]] = []
    scripts = [
        [
            _Chunk(content="all done"),
            _Chunk(content=None, finish_reason="stop"),
        ],
    ]
    monkeypatch.setattr(
        adapter_module,
        "AsyncOpenAI",
        lambda **kw: _FakeOpenAIClient(scripts=scripts, calls=calls, **kw),
    )

    adapter = OpenAICompatibleAdapter(
        provider="vllm",
        label="Test",
        api_base="https://api.example.com",
        api_key="k",
        model="m",
        require_api_key=False,
    )
    text = _collect(adapter, [{"role": "user", "content": "hi"}], _StubAgent())
    assert text == "all done"
    assert len(calls) == 1


def test_openai_adapter_skips_continuation_for_guided_json(monkeypatch):
    """Continuing a guided-JSON response is brittle — adapter should bail out."""
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", None)
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_CONTINUATION_ROUNDS", 3)

    calls: list[dict[str, Any]] = []
    scripts = [
        [
            _Chunk(content='{"partial":'),
            _Chunk(content=None, finish_reason="length"),
        ],
    ]
    monkeypatch.setattr(
        adapter_module,
        "AsyncOpenAI",
        lambda **kw: _FakeOpenAIClient(scripts=scripts, calls=calls, **kw),
    )

    adapter = OpenAICompatibleAdapter(
        provider="vllm",
        label="Test",
        api_base="https://api.example.com",
        api_key="k",
        model="m",
        require_api_key=False,
    )
    agent = _StubAgent()
    agent.guided_json = {"type": "object"}  # type: ignore[attr-defined]
    text = _collect(adapter, [{"role": "user", "content": "hi"}], agent)

    assert len(calls) == 1
    assert "guided-JSON" in text


# ---------------------------------------------------------------------------
# Anthropic adapter
# ---------------------------------------------------------------------------


class _FakeAnthropicResponse:
    def __init__(self, lines: list[str], status_code: int = 200):
        self.status_code = status_code
        self._lines = list(lines)

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aread(self):
        return b""


class _FakeAnthropicStream:
    def __init__(self, response: _FakeAnthropicResponse):
        self._response = response

    async def __aenter__(self):
        return self._response

    async def __aexit__(self, *exc):
        return False


class _FakeAnthropicClient:
    def __init__(self, scripts: list[list[str]], calls: list[dict[str, Any]]):
        self._scripts = list(scripts)
        self._calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def stream(self, method, url, *, headers, json):  # noqa: A002 — matches httpx API
        self._calls.append({"json": json})
        lines = self._scripts.pop(0) if self._scripts else []
        return _FakeAnthropicStream(_FakeAnthropicResponse(lines))


def _sse(event: dict[str, Any]) -> str:
    return "data: " + json.dumps(event)


def _text_round(text: str, stop_reason: str) -> list[str]:
    """Build an SSE stream that emits one text block then a stop_reason."""
    return [
        _sse({"type": "content_block_start", "content_block": {"type": "text"}}),
        _sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}),
        _sse({"type": "content_block_stop"}),
        _sse({"type": "message_delta", "delta": {"stop_reason": stop_reason}}),
    ]


def test_anthropic_adapter_continues_on_max_tokens(monkeypatch):
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_CONTINUATION_ROUNDS", 3)
    monkeypatch.setattr(adapter_module, "ANTHROPIC_API_KEY", "k")

    calls: list[dict[str, Any]] = []
    scripts = [
        _text_round("part one ", "max_tokens"),
        _text_round("part two", "end_turn"),
    ]

    class _Httpx:
        AsyncClient = staticmethod(lambda **_: _FakeAnthropicClient(scripts, calls))

    monkeypatch.setattr(adapter_module, "httpx", _Httpx)

    adapter = AnthropicMessagesAdapter()
    agent = _StubAgent()
    text = asyncio.run(_drain(adapter.stream([{"role": "user", "content": "hi"}], agent)))

    assert text == "part one part two"
    assert len(calls) == 2
    # Second request must contain the partial assistant message + continue prompt
    second = calls[1]["json"]["messages"]
    assert any(m["role"] == "assistant" and "part one" in m.get("content", "") for m in second)
    assert any(m["role"] == "user" and m.get("content") == _CONTINUE_USER_PROMPT for m in second)


def test_anthropic_adapter_payload_defaults_to_8192(monkeypatch):
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", None)
    adapter = AnthropicMessagesAdapter()
    payload = adapter._payload([{"role": "user", "content": "hi"}], _StubAgent(), stream=True)
    assert payload["max_tokens"] == 8192


def test_anthropic_adapter_payload_respects_agent_override(monkeypatch):
    monkeypatch.setattr(adapter_module, "AGENTHUB_MAX_OUTPUT_TOKENS", None)
    adapter = AnthropicMessagesAdapter()
    agent = _StubAgent()
    agent.max_output_tokens = 12000  # type: ignore[attr-defined]
    payload = adapter._payload([{"role": "user", "content": "hi"}], agent, stream=True)
    assert payload["max_tokens"] == 12000


async def _drain(stream) -> str:
    out = ""
    async for piece in stream:
        out += piece
    return out

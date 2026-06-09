"""Tests for the OpenAI/Anthropic adapter continuation loop.

The adapter must transparently restart the stream when the provider truncates
with ``finish_reason == "length"`` (or Anthropic's ``stop_reason ==
"max_tokens"``) so artifact-heavy responses don't get cut mid-fence.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import pytest

import backend.adapters.openai_adapter as adapter_module
from backend.adapters.openai_adapter import (
    AnthropicMessagesAdapter,
    OpenAICompatibleAdapter,
    _CONTINUE_USER_PROMPT,
    _agent_cli_command,
)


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

import asyncio
from dataclasses import dataclass

import backend.adapters.openai_adapter as adapter_module
from backend.adapters.openai_adapter import OpenAICompatibleAdapter
from backend.services.pm.schema import TaskPlan, Verdict


@dataclass
class _Choice:
    delta: object


class _Chunk:
    def __init__(self, content):
        self.choices = [_Choice(delta=type("Delta", (), {"content": content})())]


class _Stream:
    def __aiter__(self):
        self._items = iter([_Chunk("ok")])
        return self

    async def __anext__(self):
        try:
            return next(self._items)
        except StopIteration:
            raise StopAsyncIteration


class _Completions:
    def __init__(self):
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return _Stream()


class _Chat:
    def __init__(self):
        self.completions = _Completions()


class _Client:
    latest = None

    def __init__(self, **_kwargs):
        self.chat = _Chat()
        type(self).latest = self


def _run(coro):
    return asyncio.run(coro)


def test_adapter_passes_guided_json_for_vllm(monkeypatch):
    async def run():
        monkeypatch.setattr(adapter_module, "AsyncOpenAI", _Client)
        adapter = OpenAICompatibleAdapter(
            provider="vllm",
            label="vLLM",
            api_base="http://localhost:8000",
            api_key="EMPTY",
            model="model",
            require_api_key=False,
        )
        schema = TaskPlan.model_json_schema()
        chunks = [
            chunk
            async for chunk in adapter.stream(
                [{"role": "user", "content": "plan"}],
                {"name": "Orchestrator", "provider": "vllm", "guided_json": schema},
            )
        ]

        assert chunks == ["ok"]
        assert _Client.latest.chat.completions.kwargs["extra_body"]["guided_json"] == schema

    _run(run())


def test_adapter_skips_guided_json_for_non_vllm(monkeypatch):
    async def run():
        monkeypatch.setattr(adapter_module, "AsyncOpenAI", _Client)
        adapter = OpenAICompatibleAdapter(
            provider="openai",
            label="OpenAI",
            api_base="http://localhost:8000",
            api_key="key",
            model="model",
        )
        schema = Verdict.model_json_schema()
        _ = [
            chunk
            async for chunk in adapter.stream(
                [{"role": "user", "content": "verdict"}],
                {"name": "Orchestrator", "provider": "openai", "guided_json": schema},
            )
        ]

        assert "extra_body" not in _Client.latest.chat.completions.kwargs

    _run(run())

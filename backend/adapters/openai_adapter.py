"""Multi-provider LLM adapter — routes to vLLM / Anthropic / OpenAI by agent config."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from ..agents.registry import get_agent

# ─── Configuration ─────────────────────────────────────────────────────────────
VLLM_API_BASE = os.getenv("VLLM_API_BASE", "http://100.120.169.119:8000")
VLLM_MODEL = os.getenv("VLLM_MODEL", "./model")
USE_MOCK = os.getenv("USE_MOCK", "false").lower() in ("1", "true", "yes")

# Per‑provider API keys (set these in .env)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")

# ── vLLM client (used by BugWe & Orchestrator) ────────────────────────────────
_vllm_client = AsyncOpenAI(
    base_url=f"{VLLM_API_BASE}/v1",
    api_key="EMPTY",
)

# ── OpenAI-compatible client for Codex (placeholder until key is set) ─────────
_codex_client: AsyncOpenAI | None = None
if OPENAI_API_KEY:
    _codex_client = AsyncOpenAI(
        base_url=os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1"),
        api_key=OPENAI_API_KEY,
    )

# ── DashScope client for Qwen (OpenAI-compatible) ─────────
_qwen_client: AsyncOpenAI | None = None
if DASHSCOPE_API_KEY:
    _qwen_client = AsyncOpenAI(
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key=DASHSCOPE_API_KEY,
    )


# ─── Prompt builder ───────────────────────────────────────────────────────────

def _system_prompt_for(model_name: str) -> str:
    """Read the system prompt from the agent registry."""
    agent = get_agent(model_name)
    if agent and agent.system_prompt:
        return agent.system_prompt
    return f"你是 {model_name}，一个智能 AI 助手。请用中文回复。"


def _build_chat_messages(history: list[dict[str, Any]], model_name: str) -> list[dict[str, str]]:
    """Convert internal message history into OpenAI chat format."""
    messages: list[dict[str, str]] = [
        {"role": "system", "content": _system_prompt_for(model_name)}
    ]
    for msg in history:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if role in ("user", "assistant", "system") and content:
            messages.append({"role": role, "content": content})
    return messages


# ─── Mock response (kept for demo / offline testing) ──────────────────────────

def _latest_user_prompt(messages: list[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, dict):
            content = message.get("content")
            if content:
                return str(content)
        content = getattr(message, "content", None)
        if content:
            return str(content)
    return ""


def _chunk_text(text: str, size: int = 32) -> list[str]:
    if not text:
        return []
    return [text[index : index + size] for index in range(0, len(text), size)]


def build_mock_response(messages: list[Any], model_name: str) -> dict[str, Any]:
    """Return a preset mock response per agent, used for demo / fallback."""
    prompt = _latest_user_prompt(messages)

    if model_name == "Orchestrator":
        return {
            "text": (
                "好的，我来协调完成这个任务：\n"
                "1. 分析用户需求并拆解子任务\n"
                "2. 让 BugWe 负责代码生成\n"
                "3. 让 Codex 进行代码审查\n"
                "4. 汇总结果并交付\n"
            ),
            "task_status": {
                "steps": [
                    {"name": "拆解任务", "status": "success"},
                    {"name": "分派 BugWe 代码生成", "status": "success"},
                    {"name": "分派 Codex 代码审查", "status": "success"},
                    {"name": "汇总结果", "status": "success"},
                ]
            },
            "artifact": None,
            "deployment": None,
        }

    if model_name == "BugWe":
        code = (
            'import React from "react";\n\n'
            "export default function AgentHubPreview() {\n"
            '  const agents = ["BugWe", "Claude", "Codex", "Qwen"];\n\n'
            "  return (\n"
            '    <section className="agenthub-preview">\n'
            "      <header>\n"
            "        <h1>AgentHub</h1>\n"
            "        <p>Multi-agent collaboration workspace.</p>\n"
            "      </header>\n"
            "      <ul>\n"
            "        {agents.map((agent) => (\n"
            "          <li key={agent}>{agent}</li>\n"
            "        ))}\n"
            "      </ul>\n"
            "    </section>\n"
            "  );\n"
            "}\n"
        )
        return {
            "text": code,
            "task_status": None,
            "artifact": {"type": "code", "title": "AgentHubPreview.tsx", "code": code},
            "deployment": None,
        }

    if model_name == "Codex":
        diff = (
            "--- a/src/components/AgentHubPreview.tsx\n"
            "+++ b/src/components/AgentHubPreview.tsx\n"
            "@@ -1,8 +1,13 @@\n"
            '+  return <div className="panel panel--success">AgentHub</div>;\n'
        )
        return {
            "text": diff,
            "task_status": None,
            "artifact": {"type": "diff", "title": "agenthub-preview.diff", "code": diff},
            "deployment": {"url": "https://preview.agenthub.local/live", "status": "online"},
        }

    if model_name == "Claude":
        return {
            "text": (
                f"[Claude 占位] 收到请求：{prompt}\n\n"
                "Anthropic Claude API 尚未配置密钥。请在 backend/.env 中设置 ANTHROPIC_API_KEY。"
            ),
            "task_status": None,
            "artifact": None,
            "deployment": None,
        }

    if model_name == "Qwen":
        return {
            "text": (
                f"[Qwen 占位] 收到请求：{prompt}\n\n"
                "通义千问 API 尚未配置密钥。请在 backend/.env 中设置 DASHSCOPE_API_KEY。"
            ),
            "task_status": None,
            "artifact": None,
            "deployment": None,
        }

    # Generic fallback for unknown agents
    return {
        "text": f"[{model_name}] Mock response: {prompt}\n",
        "task_status": None,
        "artifact": None,
        "deployment": None,
    }


# ─── Provider dispatcher ──────────────────────────────────────────────────────

async def call_llm_stream(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    """Stream tokens from the appropriate provider for *model_name*.

    Routing logic:
    - Looks up the agent in the registry to determine its provider.
    - vLLM → local vLLM (BugWe, Orchestrator)
    - anthropic → Anthropic Messages API (Claude) – placeholder until key is set
    - openai → OpenAI Chat Completions (Codex)
    - qwen → DashScope (Qwen)
    - placeholder → always mock
    - Falls back to mock on any error.
    """
    if USE_MOCK:
        async for chunk in _mock_stream(messages, model_name):
            yield chunk
        return

    agent = get_agent(model_name)
    provider = agent.provider if agent else "vllm"

    if provider == "vllm":
        async for chunk in _stream_vllm(messages, model_name):
            yield chunk
    elif provider == "anthropic":
        async for chunk in _stream_anthropic(messages, model_name):
            yield chunk
    elif provider == "openai":
        async for chunk in _stream_openai(messages, model_name):
            yield chunk
    elif provider == "qwen":
        async for chunk in _stream_qwen(messages, model_name):
            yield chunk
    else:
        # placeholder or unknown
        async for chunk in _mock_stream(messages, model_name):
            yield chunk


# ─── vLLM streaming (BugWe, Orchestrator) ─────────────────────────────────────

async def _stream_vllm(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    chat_messages = _build_chat_messages(messages, model_name)
    try:
        response = await _vllm_client.chat.completions.create(
            model=VLLM_MODEL,
            messages=chat_messages,
            stream=True,
            max_tokens=2048,
            temperature=0.7,
        )
        async for chunk in response:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content
    except Exception as exc:
        yield f"[vLLM 连接失败: {exc}，回退到 Mock 模式]\n\n"
        async for chunk in _mock_stream(messages, model_name):
            yield chunk


# ─── Anthropic streaming (Claude) — placeholder ───────────────────────────────

async def _stream_anthropic(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    """Placeholder: Anthropic Messages API streaming will be implemented
    once ANTHROPIC_API_KEY is configured in .env."""
    if not ANTHROPIC_API_KEY:
        yield f"[Claude 未配置] ANTHROPIC_API_KEY 为空，请在 backend/.env 中设置。\n\n"
        async for chunk in _mock_stream(messages, model_name):
            yield chunk
        return

    # TODO: Implement actual Anthropic Messages streaming
    #   import anthropic
    #   client = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
    #   async with client.messages.stream(...) as stream:
    #       async for text in stream.text_stream:
    #           yield text
    yield f"[Claude] Anthropic 接口已配置但尚未实现流式调用。\n\n"
    async for chunk in _mock_stream(messages, model_name):
        yield chunk


# ─── OpenAI streaming (Codex) — placeholder ───────────────────────────────────

async def _stream_openai(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    """Placeholder: OpenAI Chat Completions streaming for Codex.
    Will be active once OPENAI_API_KEY is configured."""
    if _codex_client is None:
        yield f"[Codex 未配置] OPENAI_API_KEY 为空，请在 backend/.env 中设置。\n\n"
        async for chunk in _mock_stream(messages, model_name):
            yield chunk
        return

    chat_messages = _build_chat_messages(messages, model_name)
    try:
        response = await _codex_client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o"),
            messages=chat_messages,
            stream=True,
            max_tokens=2048,
            temperature=0.7,
        )
        async for chunk in response:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content
    except Exception as exc:
        yield f"[OpenAI API 错误: {exc}，回退到 Mock 模式]\n\n"
        async for chunk in _mock_stream(messages, model_name):
            yield chunk


# ─── DashScope streaming (Qwen) ───────────────────────────────────────────────

async def _stream_qwen(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    """DashScope (阿里云灵积) OpenAI-compatible streaming for Qwen."""
    if _qwen_client is None:
        yield f"[Qwen 未配置] DASHSCOPE_API_KEY 为空，请在 backend/.env 中设置。\n\n"
        async for chunk in _mock_stream(messages, model_name):
            yield chunk
        return

    chat_messages = _build_chat_messages(messages, model_name)
    try:
        response = await _qwen_client.chat.completions.create(
            model=os.getenv("DASHSCOPE_MODEL", "qwen-plus"),
            messages=chat_messages,
            stream=True,
            max_tokens=2048,
            temperature=0.7,
        )
        async for chunk in response:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content
    except Exception as exc:
        yield f"[DashScope API 错误: {exc}，回退到 Mock 模式]\n\n"
        async for chunk in _mock_stream(messages, model_name):
            yield chunk


# ─── Mock stream helper ───────────────────────────────────────────────────────

async def _mock_stream(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    bundle = build_mock_response(messages, model_name)
    for chunk in _chunk_text(bundle["text"]):
        await asyncio.sleep(0.025)
        yield chunk

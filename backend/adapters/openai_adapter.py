"""Unified provider adapters for AgentHub LLM communication."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
from openai import AsyncOpenAI

from ..agents.registry import get_agent

VLLM_API_BASE = os.getenv("VLLM_API_BASE", "http://100.120.169.119:8000")
VLLM_MODEL = os.getenv("VLLM_MODEL", "./model")
USE_MOCK = os.getenv("USE_MOCK", "false").lower() in ("1", "true", "yes")

ANTHROPIC_API_BASE = os.getenv("ANTHROPIC_API_BASE", "https://api.anthropic.com")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5")
ANTHROPIC_VERSION = os.getenv("ANTHROPIC_VERSION", "2023-06-01")

OPENAI_API_BASE = os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o")

DASHSCOPE_API_BASE = os.getenv("DASHSCOPE_API_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1")
DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
DASHSCOPE_MODEL = os.getenv("DASHSCOPE_MODEL", "qwen-plus")

CLAUDE_CODE_COMMAND = os.getenv("CLAUDE_CODE_COMMAND", "claude")
CLAUDE_CODE_MAX_TURNS = os.getenv("CLAUDE_CODE_MAX_TURNS", "3")
CODEX_COMMAND = os.getenv("CODEX_COMMAND", "")
CODEX_SANDBOX = os.getenv("CODEX_SANDBOX", "read-only")
AGENT_CLI_TIMEOUT_SECONDS = float(os.getenv("AGENT_CLI_TIMEOUT_SECONDS", "180"))


@dataclass(frozen=True)
class AdapterTestResult:
    ok: bool
    message: str


class AgentAdapter(ABC):
    provider: str
    label: str

    @abstractmethod
    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        """Stream a provider response as plain text chunks."""
        if False:
            yield ""

    @abstractmethod
    async def test(self, agent: Any) -> AdapterTestResult:
        """Test whether this adapter can reach its configured provider."""


def _attr(source: Any, key: str, default: Any = "") -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _agent_name(agent: Any) -> str:
    return str(_attr(agent, "name", "Agent"))


def _agent_model(agent: Any, default: str = "") -> str:
    return str(_attr(agent, "model", "") or default).strip()


def _agent_api_base(agent: Any, default: str = "") -> str:
    return str(_attr(agent, "api_base", "") or _attr(agent, "apiBase", "") or default).strip().rstrip("/")


def _agent_api_key(agent: Any, default: str = "") -> str:
    return str(_attr(agent, "api_key", "") or _attr(agent, "apiKey", "") or default).strip()


def _system_prompt_for(agent: Any) -> str:
    name = _agent_name(agent)
    configured = str(_attr(agent, "system_prompt", "") or _attr(agent, "systemPrompt", "")).strip()
    if configured:
        return configured

    builtin = get_agent(name)
    if builtin and builtin.system_prompt:
        return builtin.system_prompt
    return f"你是 {name}，一个智能 AI 助手。请用中文回复。"


def _build_openai_messages(history: list[dict[str, Any]], agent: Any) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = [{"role": "system", "content": _system_prompt_for(agent)}]
    for msg in history:
        role = str(msg.get("role", "user"))
        content = str(msg.get("content", ""))
        if role in ("user", "assistant", "system") and content:
            messages.append({"role": role, "content": content})
    return messages


def _build_anthropic_messages(history: list[dict[str, Any]]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for msg in history:
        if msg.get("role") == "system":
            continue
        role = "assistant" if msg.get("role") == "assistant" else "user"
        content = str(msg.get("content", "")).strip()
        if not content:
            continue
        if normalized and normalized[-1]["role"] == role:
            normalized[-1]["content"] = f"{normalized[-1]['content']}\n\n{content}"
        else:
            normalized.append({"role": role, "content": content})
    if not normalized:
        normalized.append({"role": "user", "content": "ping"})
    if normalized[0]["role"] != "user":
        normalized.insert(0, {"role": "user", "content": "继续。"})
    return normalized


def _anthropic_system_prompt(history: list[dict[str, Any]], agent: Any) -> str:
    parts = [_system_prompt_for(agent)]
    for msg in history:
        if msg.get("role") != "system":
            continue
        content = str(msg.get("content", "")).strip()
        if content:
            parts.append(content)
    return "\n\n".join(parts)


def _openai_base_url(api_base: str) -> str:
    clean = api_base.strip().rstrip("/")
    return clean if clean.endswith("/v1") else f"{clean}/v1"


def _history_to_prompt(messages: list[Any], agent: Any) -> str:
    lines = [f"系统角色：{_system_prompt_for(agent)}", ""]
    for message in messages:
        role = str(_attr(message, "role", "user"))
        content = str(_attr(message, "content", "")).strip()
        if not content:
            continue
        label = "用户" if role == "user" else "助手"
        lines.append(f"{label}：{content}")
    return "\n".join(lines).strip()


async def _run_cli(args: list[str], *, timeout: float = AGENT_CLI_TIMEOUT_SECONDS) -> tuple[int, str, str]:
    executable = shutil.which(args[0]) or args[0]
    try:
        process = await asyncio.create_subprocess_exec(
            executable,
            *args[1:],
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return 127, "", f"未找到命令 {args[0]}"
    except OSError as exc:
        return 126, "", str(exc)

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        return 124, "", f"命令超过 {timeout:.0f}s 未完成"
    return (
        int(process.returncode or 0),
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )

class MockAdapter(AgentAdapter):
    provider = "mock"
    label = "Mock"

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        async for chunk in _mock_stream(messages, _agent_name(agent)):
            yield chunk

    async def test(self, agent: Any) -> AdapterTestResult:
        return AdapterTestResult(True, f"{_agent_name(agent)} 当前使用本地 Mock 响应")


class OpenAICompatibleAdapter(AgentAdapter):
    def __init__(
        self,
        *,
        provider: str,
        label: str,
        api_base: str = "",
        api_key: str = "",
        model: str = "",
        key_name: str = "API Key",
        require_api_key: bool = True,
        timeout: float = 30.0,
    ) -> None:
        self.provider = provider
        self.label = label
        self.api_base = api_base
        self.api_key = api_key
        self.model = model
        self.key_name = key_name
        self.require_api_key = require_api_key
        self.timeout = timeout

    def _config(self, agent: Any) -> tuple[str, str, str, str | None]:
        name = _agent_name(agent)
        api_base = _agent_api_base(agent, self.api_base)
        api_key = _agent_api_key(agent, self.api_key)
        model = _agent_model(agent, self.model)

        if not api_base:
            return api_base, api_key, model, f"{name} 缺少 API Base"
        if self.require_api_key and not api_key:
            return api_base, api_key, model, f"{name} 未配置 {self.key_name}，请在 backend/.env 或联系人配置中设置"
        if not model:
            return api_base, api_key, model, f"{name} 缺少底层模型名称"
        return api_base, api_key or "EMPTY", model, None

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        api_base, api_key, model, error = self._config(agent)
        name = _agent_name(agent)
        if error:
            yield f"[{self.label} 配置错误] {error}\n\n"
            return

        client = AsyncOpenAI(base_url=_openai_base_url(api_base), api_key=api_key, timeout=self.timeout)
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=_build_openai_messages(messages, agent),
                stream=True,
                max_tokens=2048,
                temperature=0.7,
            )
            async for chunk in response:
                delta = chunk.choices[0].delta
                if delta.content:
                    yield delta.content
        except Exception as exc:
            yield f"[{name} {self.label} API 错误: {exc}]\n\n"

    async def test(self, agent: Any) -> AdapterTestResult:
        api_base, api_key, model, error = self._config(agent)
        name = _agent_name(agent)
        if error:
            return AdapterTestResult(False, error)

        client = AsyncOpenAI(base_url=_openai_base_url(api_base), api_key=api_key, timeout=10.0)
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": "ping"}],
                stream=False,
                max_tokens=4,
                temperature=0,
            )
            if response.choices:
                return AdapterTestResult(True, f"{name} {self.label} 连接正常，模型 {model} 已响应")
            return AdapterTestResult(True, f"{name} {self.label} 连接正常，模型 {model} 已返回结果")
        except Exception as exc:
            return AdapterTestResult(False, f"{name} {self.label} 连接失败：{exc}")


class AnthropicMessagesAdapter(AgentAdapter):
    provider = "anthropic"
    label = "Anthropic"

    def _config(self, agent: Any) -> tuple[str, str, str | None]:
        name = _agent_name(agent)
        api_key = _agent_api_key(agent, ANTHROPIC_API_KEY)
        model = _agent_model(agent, ANTHROPIC_MODEL)
        if not api_key:
            return api_key, model, f"{name} 未配置 ANTHROPIC_API_KEY，请在 backend/.env 中设置"
        if not model:
            return api_key, model, f"{name} 缺少 Anthropic 模型名称"
        return api_key, model, None

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

    def _api_base(self, agent: Any) -> str:
        return _agent_api_base(agent, ANTHROPIC_API_BASE)

    def _payload(self, messages: list[Any], agent: Any, *, stream: bool) -> dict[str, Any]:
        return {
            "model": _agent_model(agent, ANTHROPIC_MODEL),
            "max_tokens": 2048 if stream else 4,
            "temperature": 0.7 if stream else 0,
            "system": _anthropic_system_prompt(messages, agent),
            "messages": _build_anthropic_messages(messages),
            "stream": stream,
        }

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        api_key, model, error = self._config(agent)
        name = _agent_name(agent)
        if error:
            yield f"[Anthropic 配置错误] {error}\n\n"
            return

        url = f"{self._api_base(agent).rstrip('/')}/v1/messages"
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                async with client.stream("POST", url, headers=self._headers(api_key), json=self._payload(messages, agent, stream=True)) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="replace")
                        yield f"[{name} Anthropic API 错误: HTTP {response.status_code} {body}]\n\n"
                        return
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        data = line.removeprefix("data: ").strip()
                        if not data or data == "[DONE]":
                            continue
                        event = json.loads(data)
                        if event.get("type") == "content_block_delta":
                            delta = event.get("delta", {})
                            if delta.get("type") == "text_delta" and delta.get("text"):
                                yield str(delta["text"])
        except Exception as exc:
            yield f"[{name} Anthropic API 错误: {exc}]\n\n"

    async def test(self, agent: Any) -> AdapterTestResult:
        api_key, model, error = self._config(agent)
        name = _agent_name(agent)
        if error:
            return AdapterTestResult(False, error)

        url = f"{self._api_base(agent).rstrip('/')}/v1/messages"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    url,
                    headers=self._headers(api_key),
                    json=self._payload([{"role": "user", "content": "ping"}], agent, stream=False),
                )
            if response.status_code >= 400:
                return AdapterTestResult(False, f"{name} Anthropic 连接失败：HTTP {response.status_code} {response.text}")
            return AdapterTestResult(True, f"{name} Anthropic 连接正常，模型 {model} 已响应")
        except Exception as exc:
            return AdapterTestResult(False, f"{name} Anthropic 连接失败：{exc}")


class ClaudeCodeAdapter(AgentAdapter):
    provider = "claude_code"
    label = "Claude Code"

    def _command(self) -> str:
        return str(os.getenv("CLAUDE_CODE_COMMAND", CLAUDE_CODE_COMMAND)).strip() or "claude"

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        command = self._command()
        if shutil.which(command) is None:
            yield f"[Claude Code 未安装] 未找到命令 {command}，请安装 Claude Code CLI 或设置 CLAUDE_CODE_COMMAND。\n\n"
            return

        prompt = _history_to_prompt(messages, agent)
        args = [command, "-p", prompt, "--output-format", "json", "--max-turns", CLAUDE_CODE_MAX_TURNS]
        model = _agent_model(agent)
        if model:
            args.extend(["--model", model])

        code, stdout, stderr = await _run_cli(args)
        if code != 0:
            yield f"[Claude Code 错误: {stderr or stdout or f'exit code {code}'}]\n\n"
            return
        try:
            payload = json.loads(stdout)
            yield str(payload.get("result") or payload.get("message") or stdout)
        except json.JSONDecodeError:
            yield stdout

    async def test(self, agent: Any) -> AdapterTestResult:
        command = self._command()
        if shutil.which(command) is None:
            return AdapterTestResult(False, f"Claude Code 未安装：未找到命令 {command}")
        code, stdout, stderr = await _run_cli([command, "--version"], timeout=15.0)
        if code != 0:
            return AdapterTestResult(False, f"Claude Code 命令不可用：{stderr or stdout or f'exit code {code}'}")
        return AdapterTestResult(True, f"Claude Code CLI 可用：{(stdout or stderr).strip()}")


class CodexCliAdapter(AgentAdapter):
    provider = "codex_cli"
    label = "Codex CLI"

    def _command(self) -> str:
        configured = str(os.getenv("CODEX_COMMAND", CODEX_COMMAND)).strip()
        if configured:
            return configured
        local_app_data = os.getenv("LOCALAPPDATA", "")
        bundled = os.path.join(local_app_data, "OpenAI", "Codex", "bin", "codex.exe")
        if local_app_data and os.path.exists(bundled):
            return bundled
        return "codex"

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        command = self._command()
        if shutil.which(command) is None:
            yield f"[Codex CLI 未安装] 未找到命令 {command}，请安装 Codex CLI 或设置 CODEX_COMMAND。\n\n"
            return

        prompt = _history_to_prompt(messages, agent)
        args = [command, "exec", "--sandbox", CODEX_SANDBOX, "--skip-git-repo-check", prompt]
        code, stdout, stderr = await _run_cli(args)
        if code != 0:
            yield f"[Codex CLI 错误: {stderr or stdout or f'exit code {code}'}]\n\n"
            return
        yield stdout

    async def test(self, agent: Any) -> AdapterTestResult:
        command = self._command()
        if shutil.which(command) is None:
            return AdapterTestResult(False, f"Codex CLI 未安装：未找到命令 {command}")
        code, stdout, stderr = await _run_cli([command, "--version"], timeout=15.0)
        if code != 0:
            return AdapterTestResult(False, f"Codex CLI 命令不可用：{stderr or stdout or f'exit code {code}'}")
        return AdapterTestResult(True, f"Codex CLI 可用：{(stdout or stderr).strip()}")


_MOCK_ADAPTER = MockAdapter()
_ADAPTERS: dict[str, AgentAdapter] = {
    "vllm": OpenAICompatibleAdapter(
        provider="vllm",
        label="vLLM",
        api_base=VLLM_API_BASE,
        api_key="EMPTY",
        model=VLLM_MODEL,
        require_api_key=False,
        timeout=60.0,
    ),
    "openai": OpenAICompatibleAdapter(
        provider="openai",
        label="OpenAI",
        api_base=OPENAI_API_BASE,
        api_key=OPENAI_API_KEY,
        model=OPENAI_MODEL,
        key_name="OPENAI_API_KEY",
    ),
    "qwen": OpenAICompatibleAdapter(
        provider="qwen",
        label="DashScope",
        api_base=DASHSCOPE_API_BASE,
        api_key=DASHSCOPE_API_KEY,
        model=DASHSCOPE_MODEL,
        key_name="DASHSCOPE_API_KEY",
    ),
    "anthropic": AnthropicMessagesAdapter(),
    "claude_code": ClaudeCodeAdapter(),
    "codex_cli": CodexCliAdapter(),
    "openai_compatible": OpenAICompatibleAdapter(
        provider="openai_compatible",
        label="OpenAI-compatible",
        key_name="API Key",
    ),
}


def get_provider_adapter(provider: str) -> AgentAdapter:
    return _ADAPTERS.get(provider, _MOCK_ADAPTER)


def list_supported_providers() -> list[str]:
    return sorted(_ADAPTERS)


async def call_llm_stream(messages: list[Any], model_name: str, agent_override: Any | None = None) -> AsyncIterator[str]:
    agent = agent_override or get_agent(model_name) or {"name": model_name, "provider": "vllm"}
    if USE_MOCK:
        adapter = _MOCK_ADAPTER
    else:
        adapter = get_provider_adapter(str(_attr(agent, "provider", "vllm")))
    async for chunk in adapter.stream(messages, agent):
        yield chunk


async def test_openai_compatible_connection(api_base: str, api_key: str, model: str) -> tuple[bool, str]:
    adapter = get_provider_adapter("openai_compatible")
    result = await adapter.test(
        {
            "name": "自定义 Agent",
            "provider": "openai_compatible",
            "api_base": api_base,
            "api_key": api_key,
            "model": model,
        }
    )
    return result.ok, result.message


async def test_agent_connection(agent: Any) -> tuple[bool, str]:
    adapter = _MOCK_ADAPTER if USE_MOCK else get_provider_adapter(str(_attr(agent, "provider", "vllm")))
    result = await adapter.test(agent)
    return result.ok, result.message


async def test_agent_connection_config(provider: str, api_base: str, api_key: str, model: str, name: str = "自定义 Agent") -> tuple[bool, str]:
    return await test_agent_connection(
        {
            "name": name,
            "provider": provider,
            "api_base": api_base,
            "api_key": api_key,
            "model": model,
        }
    )


async def test_builtin_agent_connection(agent: Any) -> tuple[bool, str]:
    return await test_agent_connection(agent)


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
    prompt = _latest_user_prompt(messages)

    if model_name == "Orchestrator":
        return {
            "text": (
                "好的，我来协调完成这个任务：\n"
                "1. 分析用户需求并拆解子任务\n"
                "2. 让 BugWe 负责代码生成\n"
                "3. 让 Codex 进行代码审查\n"
                "4. 汇总结论并交付\n"
            ),
            "task_status": None,
            "artifact": None,
            "deployment": None,
        }

    if model_name == "BugWe":
        code = (
            'import React from "react";\n\n'
            "export default function AgentHubPreview() {\n"
            '  const agents = ["BugWe", "Claude", "Codex", "Qwen"];\n\n'
            "  return <section className=\"agenthub-preview\">AgentHub</section>;\n"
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
            "text": f"[Claude Mock] 收到请求：{prompt}\n\n请配置 ANTHROPIC_API_KEY 后使用真实 Claude API。",
            "task_status": None,
            "artifact": None,
            "deployment": None,
        }

    if model_name == "Qwen":
        return {
            "text": f"[Qwen Mock] 收到请求：{prompt}\n\n请配置 DASHSCOPE_API_KEY 后使用真实 DashScope API。",
            "task_status": None,
            "artifact": None,
            "deployment": None,
        }

    return {
        "text": f"[{model_name}] Mock response: {prompt}\n",
        "task_status": None,
        "artifact": None,
        "deployment": None,
    }


async def _mock_stream(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    bundle = build_mock_response(messages, model_name)
    for chunk in _chunk_text(bundle["text"]):
        await asyncio.sleep(0.025)
        yield chunk

"""Unified provider adapters for AgentHub LLM communication."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
from openai import AsyncOpenAI

from ..agents.registry import get_agent
from ..services.multimodal import (
    build_anthropic_user_content,
    build_openai_user_content,
    summarize_attachments_as_text,
)
from ..services.settings import get_runtime_cli_command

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


def _env_optional_int(name: str) -> int | None:
    """Return an int env var if set to a positive value, otherwise None.

    Returning None lets us *omit* ``max_tokens`` from the API payload so the
    provider can use its own model-aware default (mirrors Cline / Aider /
    Cursor behaviour — see docs/AI_COLLAB_LOG.md). We only send an explicit
    value when the operator opts in.
    """
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


# Optional per-deployment cap; default is to omit max_tokens entirely.
AGENTHUB_MAX_OUTPUT_TOKENS = _env_optional_int("AGENTHUB_MAX_OUTPUT_TOKENS")
# Safety net so a stuck-at-"length" loop cannot run forever.
AGENTHUB_MAX_CONTINUATION_ROUNDS = max(0, int(os.getenv("AGENTHUB_MAX_CONTINUATION_ROUNDS", "3") or 0))

# Instruction we feed back when the provider truncated due to max-tokens.
# Kept in English + Chinese so multilingual models follow it reliably.
_CONTINUE_USER_PROMPT = (
    "Continue exactly from where you stopped. Do not repeat any content already produced; "
    "do not restart, summarise, or apologise. If you were inside a code or artifact block, "
    "resume in the same block and close it properly.\n"
    "请从你刚才中断的位置继续输出，不要重复已生成的内容，不要重启、总结或道歉；"
    "若仍处于代码或产物块中，请在同一块内继续并正确闭合。"
)


@dataclass(frozen=True)
class AdapterTestResult:
    ok: bool
    message: str


@dataclass(slots=True)
class ToolCallDelta:
    id: str
    name: str
    arguments: dict[str, Any]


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


def _agent_guided_json(agent: Any) -> dict[str, Any] | None:
    value = _attr(agent, "guided_json", None) or _attr(agent, "guidedJson", None)
    return value if isinstance(value, dict) else None


def _agent_tools(agent: Any) -> list[dict[str, Any]]:
    value = _attr(agent, "tools", None)
    return value if isinstance(value, list) else []


def _tool_name_from_provider(name: str) -> str:
    return str(name or "").replace("__", ".")


def _tool_name_for_provider(name: str) -> str:
    return str(name or "").replace(".", "__")


def _agent_max_output_tokens(agent: Any) -> int | None:
    """Resolve max_tokens for a given agent.

    Precedence: agent override → AGENTHUB_MAX_OUTPUT_TOKENS env → None (omit
    from payload). Returning None is intentional — modern providers
    (DashScope/Qwen, DeepSeek, vLLM, OpenAI) default to the model's own
    max-output budget when the field is absent, which is what we want for
    artifact-heavy responses.
    """
    raw = _attr(agent, "max_output_tokens", None)
    if raw in (None, ""):
        raw = _attr(agent, "maxOutputTokens", None)
    if raw in (None, ""):
        raw = _attr(agent, "max_tokens", None)
    if raw in (None, ""):
        return AGENTHUB_MAX_OUTPUT_TOKENS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return AGENTHUB_MAX_OUTPUT_TOKENS
    return value if value > 0 else AGENTHUB_MAX_OUTPUT_TOKENS


def _agent_cli_command(agent: Any) -> str:
    return str(
        _attr(agent, "command", "")
        or _attr(agent, "command_path", "")
        or _attr(agent, "commandPath", "")
        or _attr(agent, "cli_command", "")
    ).strip()


def _cli_default_command(provider: str) -> str:
    if provider == "claude_code":
        return "claude"
    if provider == "codex_cli":
        local_app_data = os.getenv("LOCALAPPDATA", "")
        bundled = os.path.join(local_app_data, "OpenAI", "Codex", "bin", "codex.exe")
        if local_app_data and os.path.exists(bundled):
            return bundled
        return "codex"
    if provider == "gemini_cli":
        return "gemini"
    return ""


def _resolve_cli_command(provider: str, agent: Any) -> tuple[str, str]:
    agent_command = _agent_cli_command(agent)
    if agent_command:
        return agent_command, "agent"

    runtime_command = get_runtime_cli_command(provider)
    if runtime_command:
        return runtime_command, "runtime"

    env_name = {
        "claude_code": "CLAUDE_CODE_COMMAND",
        "codex_cli": "CODEX_COMMAND",
        "gemini_cli": "GEMINI_COMMAND",
    }.get(provider, "")
    if env_name:
        env_command = str(os.getenv(env_name, "")).strip()
        if env_command:
            return env_command, "env"

    default_command = _cli_default_command(provider)
    if default_command:
        return default_command, "auto"

    return "", "missing"


def describe_cli_provider(provider: str, agent: Any | None = None) -> dict[str, Any]:
    command, source = _resolve_cli_command(provider, agent or {})
    available = bool(command and (os.path.exists(command) or shutil.which(command)))
    provider_info = {
        "claude_code": {"label": "Claude Code", "envName": "CLAUDE_CODE_COMMAND", "helpText": "可填 claude、claude.cmd，或完整可执行文件路径。"},
        "codex_cli": {"label": "Codex CLI", "envName": "CODEX_COMMAND", "helpText": "可填 codex、codex.exe，或完整可执行文件路径。"},
        "gemini_cli": {"label": "Gemini CLI", "envName": "GEMINI_COMMAND", "helpText": "可填 gemini，或完整可执行文件路径（如 npm 全局安装的 gemini）。"},
    }
    info = provider_info.get(provider, {"label": provider, "envName": "", "helpText": ""})

    return {
        "provider": provider,
        "label": info["label"],
        "envName": info["envName"],
        "configuredCommand": _agent_cli_command(agent or {}),
        "resolvedCommand": command,
        "available": available,
        "source": source,
        "helpText": info["helpText"],
        "fallbackCommand": _cli_default_command(provider),
    }


def _system_prompt_for(agent: Any) -> str:
    name = _agent_name(agent)
    configured = str(_attr(agent, "system_prompt", "") or _attr(agent, "systemPrompt", "")).strip()
    if configured:
        return configured

    builtin = get_agent(name)
    if builtin and builtin.system_prompt:
        return builtin.system_prompt
    return f"你是 {name}，一个智能 AI 助手。请用中文回复。"


def _build_openai_messages(history: list[dict[str, Any]], agent: Any) -> list[dict[str, Any]]:
    """Build OpenAI-style messages with a single leading system message.

    Some chat templates (Qwen3, certain Llama variants served via vLLM) accept
    only one system message at index 0; additional system messages get rendered
    mid-conversation and the server rejects the request with
    "System message must be at the beginning." We defensively collapse every
    system fragment we receive into one system block and strip any system
    messages that appear later in the conversation.

    User turns with image attachments are emitted as multimodal content lists
    (``[{type: text}, {type: image_url, image_url: {url: data:...}}]``) so
    vision-capable models receive the bytes; non-vision models will ignore the
    image blocks. Text-file attachments are inlined into the text block so
    plain models still see the content.
    """
    system_parts: list[str] = []
    agent_prompt = _system_prompt_for(agent).strip()
    if agent_prompt:
        system_parts.append(agent_prompt)

    conversation: list[dict[str, Any]] = []
    for msg in history:
        role = str(msg.get("role", "user"))
        raw_content = msg.get("content", "")
        content_str = str(raw_content) if raw_content is not None else ""
        attachments = msg.get("attachments") or []

        if role == "system":
            stripped = content_str.strip()
            if stripped and stripped not in system_parts:
                system_parts.append(stripped)
            continue

        if role not in ("user", "assistant"):
            continue

        if role == "user" and attachments:
            content = build_openai_user_content(content_str, attachments)
            # Drop empty multimodal messages defensively.
            if isinstance(content, list) and not content:
                continue
            if isinstance(content, str) and not content.strip():
                # No image survived encoding and no text either — skip.
                continue
            conversation.append({"role": role, "content": content})
            continue

        text = content_str.strip()
        if text:
            conversation.append({"role": role, "content": text})

    messages: list[dict[str, Any]] = []
    if system_parts:
        messages.append({"role": "system", "content": "\n\n".join(system_parts)})
    messages.extend(conversation)
    return messages


def _build_anthropic_messages(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build Anthropic Messages API content, supporting image attachments.

    The Anthropic SDK accepts either a plain string ``content`` or a list of
    content blocks (``text`` / ``image``). When a user turn has image
    attachments we emit the block-list form; turns with only text stay as
    strings to keep the payload compact.
    """
    normalized: list[dict[str, Any]] = []
    for msg in history:
        if msg.get("role") == "system":
            continue
        role = "assistant" if msg.get("role") == "assistant" else "user"
        text = str(msg.get("content", "")).strip()
        attachments = msg.get("attachments") or []

        if role == "user" and attachments:
            content = build_anthropic_user_content(text, attachments)
            if isinstance(content, list) and not content:
                continue
            if isinstance(content, str) and not content:
                continue
            # Don't merge multimodal turns with neighbours — keep the block list intact.
            normalized.append({"role": role, "content": content})
            continue

        if not text:
            continue
        if normalized and normalized[-1]["role"] == role and isinstance(normalized[-1]["content"], str):
            normalized[-1]["content"] = f"{normalized[-1]['content']}\n\n{text}"
        else:
            normalized.append({"role": role, "content": text})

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
    """Flatten history into a single text prompt for CLI-style providers.

    CLI agents (Claude Code, Codex, Gemini CLI) accept a single prompt string
    over stdin/argv. Attachments are summarised as metadata only — the spec
    keeps local file-system access scoped to the desktop client (§2.6 P2), so
    we deliberately do not leak server-side disk paths into the CLI prompt.
    Users who need vision should pick a vision-capable OpenAI/Anthropic agent.
    """
    lines = [f"系统角色：{_system_prompt_for(agent)}", ""]
    for message in messages:
        role = str(_attr(message, "role", "user"))
        content = str(_attr(message, "content", "")).strip()
        attachments = _attr(message, "attachments", []) or []
        if not content and not attachments:
            continue
        label = "用户" if role == "user" else "助手"
        if attachments and role == "user":
            summary = summarize_attachments_as_text(attachments)
            content = f"{content}\n\n{summary}".strip() if content else summary
        lines.append(f"{label}：{content}")
    return "\n".join(lines).strip()


def _decode_output(data: bytes | None) -> str:
    """Decode CLI output that may mix UTF-8 agent text with local tool logs.

    Codex itself emits UTF-8, but on Windows some process-management helpers
    can write localized CP936/ANSI lines into the same stdout/stderr stream.
    Decoding the whole buffer with the system locale turns the valid UTF-8
    model answer into mojibake, so fall back per line instead.
    """
    if not data:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass

    encodings = ["utf-8"]
    try:
        import locale
        sys_enc = locale.getpreferredencoding(False)
        if sys_enc and sys_enc.lower() not in ("utf-8", "utf8"):
            encodings.append(sys_enc)
    except Exception:
        pass
    if sys.platform == "win32":
        encodings.extend(["mbcs", "gb18030"])

    decoded: list[str] = []
    for line in data.splitlines(keepends=True):
        for encoding in encodings:
            try:
                decoded.append(line.decode(encoding))
                break
            except (LookupError, UnicodeDecodeError):
                continue
        else:
            decoded.append(line.decode("utf-8", errors="replace"))
    return "".join(decoded)


def _clean_cli_output(text: str) -> str:
    """Strip Windows process-management noise from CLI output."""
    import re
    # Remove lines that are clearly process management: "成功: 已终止 PID ...", "SUCCESS: ..."
    text = re.sub(
        r'^\s*(?:成功|SUCCESS)\s*[:：]\s*(?:已终止\s*)?(?:PID\s+\d+|The process with PID\s+\d+).*$',
        '',
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    # Remove empty lines created by the above
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


async def _run_cli(
    args: list[str],
    *,
    timeout: float = AGENT_CLI_TIMEOUT_SECONDS,
    input_text: str | None = None,
) -> tuple[int, str, str]:
    import subprocess

    executable = shutil.which(args[0]) or args[0]
    input_bytes = input_text.encode("utf-8") if input_text is not None else None
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    if sys.platform != "win32":
        env.setdefault("LC_ALL", "C.UTF-8")
        env.setdefault("LANG", "C.UTF-8")
    try:
        process = await asyncio.create_subprocess_exec(
            executable,
            *args[1:],
            stdin=asyncio.subprocess.PIPE if input_bytes is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
    except (NotImplementedError, RuntimeError):
        loop = asyncio.get_running_loop()
        try:
            result = await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    lambda: subprocess.run(
                        [executable, *args[1:]],
                        input=input_bytes,
                        capture_output=True,
                        env=env,
                        timeout=timeout,
                    ),
                ),
                timeout=timeout + 5,
            )
            return (
                result.returncode,
                _clean_cli_output(_decode_output(result.stdout)),
                _clean_cli_output(_decode_output(result.stderr)),
            )
        except subprocess.TimeoutExpired:
            return 124, "", f"命令超过 {timeout:.0f}s 未完成"
        except FileNotFoundError:
            return 127, "", f"未找到命令 {args[0]}"
        except OSError as exc:
            return 126, "", str(exc)
    except FileNotFoundError:
        return 127, "", f"未找到命令 {args[0]}"
    except OSError as exc:
        return 126, "", str(exc)

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(input_bytes), timeout=timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        return 124, "", f"命令超过 {timeout:.0f}s 未完成"
    return (
        int(process.returncode or 0),
        _clean_cli_output(_decode_output(stdout)),
        _clean_cli_output(_decode_output(stderr)),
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
        guided_json = _agent_guided_json(agent)
        max_output_tokens = _agent_max_output_tokens(agent)

        # Continuation loop: when the provider truncates due to max_tokens we
        # transparently send an assistant(partial) + user("continue") pair so
        # the visible output stays a single uninterrupted stream. Bounded by
        # AGENTHUB_MAX_CONTINUATION_ROUNDS so a model stuck at finish_reason
        # == "length" can't burn budget forever.
        history: list[dict[str, Any]] = list(messages)
        rounds_left = AGENTHUB_MAX_CONTINUATION_ROUNDS
        try:
            while True:
                kwargs: dict[str, Any] = {
                    "model": model,
                    "messages": _build_openai_messages(history, agent),
                    "stream": True,
                    "temperature": 0.7,
                }
                if max_output_tokens is not None:
                    kwargs["max_tokens"] = max_output_tokens
                if guided_json and self.provider == "vllm":
                    kwargs["extra_body"] = {"guided_json": guided_json}
                tools = _agent_tools(agent)
                if tools and not guided_json:
                    kwargs["tools"] = tools
                    kwargs["tool_choice"] = "auto"

                response = await client.chat.completions.create(**kwargs)
                # Track think-open state so we can bracket DeepSeek R1 / vLLM
                # reasoning-parser output with `<think>…</think>`. Many newer
                # OpenAI-compatible servers expose chain-of-thought via a
                # separate `delta.reasoning_content` (sometimes
                # `delta.reasoning`) field instead of `<think>` tags in the
                # visible text — normalise both paths into the same in-text
                # marker the parser already handles.
                in_think = False
                accumulated_text = ""
                finish_reason: str | None = None
                tool_call_chunks: dict[int, dict[str, Any]] = {}
                async for chunk in response:
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    delta = choice.delta
                    if getattr(choice, "finish_reason", None):
                        finish_reason = choice.finish_reason
                    reasoning_part = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
                    text_part = delta.content
                    for item in getattr(delta, "tool_calls", None) or []:
                        index = int(getattr(item, "index", 0) or 0)
                        bucket = tool_call_chunks.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        if getattr(item, "id", None):
                            bucket["id"] = str(item.id)
                        function = getattr(item, "function", None)
                        if function is not None:
                            if getattr(function, "name", None):
                                bucket["name"] += str(function.name)
                            if getattr(function, "arguments", None):
                                bucket["arguments"] += str(function.arguments)

                    if reasoning_part:
                        if not in_think:
                            yield "<think>"
                            in_think = True
                        yield str(reasoning_part)
                    if text_part:
                        if in_think:
                            yield "</think>"
                            in_think = False
                        accumulated_text += text_part
                        yield text_part
                if in_think:
                    yield "</think>"

                if finish_reason == "tool_calls" and tool_call_chunks:
                    calls: list[ToolCallDelta] = []
                    for index in sorted(tool_call_chunks):
                        item = tool_call_chunks[index]
                        raw_arguments = str(item.get("arguments") or "{}")
                        try:
                            arguments = json.loads(raw_arguments) if raw_arguments.strip() else {}
                        except json.JSONDecodeError:
                            arguments = {"_raw": raw_arguments}
                        calls.append(
                            ToolCallDelta(
                                id=str(item.get("id") or f"tool-call-{index}"),
                                name=_tool_name_from_provider(str(item.get("name") or "")),
                                arguments=arguments,
                            )
                        )
                    yield {"type": "tool_calls", "calls": calls}
                    break

                # Only continue when the cut-off was a token-budget truncation
                # *and* the model actually produced visible content this round
                # (otherwise we'd loop on an empty reply). Guided-JSON
                # responses are also skipped — JSON continuation is brittle
                # and the schema-constrained payload is rarely truncated.
                if finish_reason != "length" or not accumulated_text.strip():
                    break
                if rounds_left <= 0:
                    yield "\n\n[输出被截断：已达到最大续写轮次]"
                    break
                if guided_json and self.provider == "vllm":
                    yield "\n\n[输出被截断：guided-JSON 模式不支持自动续写]"
                    break
                rounds_left -= 1
                history = list(history) + [
                    {"role": "assistant", "content": accumulated_text},
                    {"role": "user", "content": _CONTINUE_USER_PROMPT},
                ]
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
        # Anthropic's API *requires* max_tokens (unlike OpenAI where it can be
        # omitted). We still let operators tune via env / per-agent override,
        # but fall back to a generous default that fits a full single-file
        # HTML artifact. 8192 is the standard ceiling for Sonnet/Haiku
        # without the extended-output beta header.
        if stream:
            configured = _agent_max_output_tokens(agent)
            max_tokens = configured if configured is not None else 8192
        else:
            max_tokens = 4
        return {
            "model": _agent_model(agent, ANTHROPIC_MODEL),
            "max_tokens": max_tokens,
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
        history: list[dict[str, Any]] = list(messages)
        rounds_left = AGENTHUB_MAX_CONTINUATION_ROUNDS
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                while True:
                    async with client.stream(
                        "POST",
                        url,
                        headers=self._headers(api_key),
                        json=self._payload(history, agent, stream=True),
                    ) as response:
                        if response.status_code >= 400:
                            body = (await response.aread()).decode("utf-8", errors="replace")
                            yield f"[{name} Anthropic API 错误: HTTP {response.status_code} {body}]\n\n"
                            return
                        # Anthropic extended thinking emits a separate content
                        # block of type=thinking, streamed via `thinking_delta`
                        # events. Track which kind of block is currently
                        # active so we can bracket the reasoning with
                        # `<think>…</think>` and let the rest of the pipeline
                        # treat it like any other source of chain-of-thought.
                        active_block_type: str | None = None
                        in_think = False
                        accumulated_text = ""
                        stop_reason: str | None = None
                        async for line in response.aiter_lines():
                            if not line.startswith("data: "):
                                continue
                            data = line.removeprefix("data: ").strip()
                            if not data or data == "[DONE]":
                                continue
                            event = json.loads(data)
                            etype = event.get("type")

                            if etype == "content_block_start":
                                active_block_type = (event.get("content_block") or {}).get("type")
                                if active_block_type == "thinking" and not in_think:
                                    yield "<think>"
                                    in_think = True
                                elif active_block_type != "thinking" and in_think:
                                    yield "</think>"
                                    in_think = False
                                continue

                            if etype == "content_block_delta":
                                delta = event.get("delta", {})
                                dtype = delta.get("type")
                                if dtype == "text_delta" and delta.get("text"):
                                    if in_think:
                                        yield "</think>"
                                        in_think = False
                                    text = str(delta["text"])
                                    accumulated_text += text
                                    yield text
                                elif dtype == "thinking_delta" and delta.get("thinking"):
                                    if not in_think:
                                        yield "<think>"
                                        in_think = True
                                    yield str(delta["thinking"])
                                continue

                            if etype == "content_block_stop" and in_think and active_block_type == "thinking":
                                yield "</think>"
                                in_think = False
                                active_block_type = None
                                continue

                            if etype == "message_delta":
                                reason = (event.get("delta") or {}).get("stop_reason")
                                if reason:
                                    stop_reason = reason
                                continue
                        if in_think:
                            yield "</think>"

                    if stop_reason != "max_tokens" or not accumulated_text.strip():
                        break
                    if rounds_left <= 0:
                        yield "\n\n[输出被截断：已达到最大续写轮次]"
                        break
                    rounds_left -= 1
                    history = list(history) + [
                        {"role": "assistant", "content": accumulated_text},
                        {"role": "user", "content": _CONTINUE_USER_PROMPT},
                    ]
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
        command, _ = _resolve_cli_command(self.provider, {})
        return command or "claude"

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        command, source = _resolve_cli_command(self.provider, agent)
        if not command or shutil.which(command) is None:
            info = describe_cli_provider(self.provider, agent)
            yield f"[Claude Code 未安装] 未找到可执行命令。当前配置：{info['resolvedCommand'] or '未配置'}，请在联系人详情里填写命令路径，或设置 {info['envName']}。\n\n"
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
        command, source = _resolve_cli_command(self.provider, agent)
        if not command or shutil.which(command) is None:
            info = describe_cli_provider(self.provider, agent)
            return AdapterTestResult(False, f"Claude Code 未配置可执行命令。当前配置：{info['resolvedCommand'] or '未配置'}。请填写命令路径或设置 {info['envName']}。")
        code, stdout, stderr = await _run_cli([command, "--version"], timeout=15.0)
        if code != 0:
            return AdapterTestResult(False, f"Claude Code 命令可见但不可执行（来源：{source}）：{stderr or stdout or f'exit code {code}'}")
        return AdapterTestResult(True, f"Claude Code CLI 可用：{(stdout or stderr).strip()}（来源：{source or 'auto'}）")


class CodexCliAdapter(AgentAdapter):
    provider = "codex_cli"
    label = "Codex CLI"

    def _command(self) -> str:
        command, _ = _resolve_cli_command(self.provider, {})
        return command or "codex"

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        command, source = _resolve_cli_command(self.provider, agent)
        if not command or shutil.which(command) is None:
            info = describe_cli_provider(self.provider, agent)
            yield f"[Codex CLI 未安装] 未找到可执行命令。当前配置：{info['resolvedCommand'] or '未配置'}，请在联系人详情里填写命令路径，或设置 {info['envName']}。\n\n"
            return

        prompt = _history_to_prompt(messages, agent)
        args = [command, "exec", "--sandbox", CODEX_SANDBOX, "--skip-git-repo-check", "-"]
        code, stdout, stderr = await _run_cli(args, input_text=prompt)
        if code != 0:
            yield f"[Codex CLI 错误: {stderr or stdout or f'exit code {code}'}]\n\n"
            return
        yield stdout

    async def test(self, agent: Any) -> AdapterTestResult:
        command, source = _resolve_cli_command(self.provider, agent)
        if not command or shutil.which(command) is None:
            info = describe_cli_provider(self.provider, agent)
            return AdapterTestResult(False, f"Codex CLI 未配置可执行命令。当前配置：{info['resolvedCommand'] or '未配置'}。请填写命令路径或设置 {info['envName']}。")
        code, stdout, stderr = await _run_cli([command, "--version"], timeout=15.0)
        if code != 0:
            return AdapterTestResult(False, f"Codex CLI 命令可见但不可执行（来源：{source}）：{stderr or stdout or f'exit code {code}'}")
        return AdapterTestResult(True, f"Codex CLI 可用：{(stdout or stderr).strip()}（来源：{source or 'auto'}）")


class GeminiCliAdapter(AgentAdapter):
    provider = "gemini_cli"
    label = "Gemini CLI"

    def _command(self) -> str:
        command, _ = _resolve_cli_command(self.provider, {})
        return command or "gemini"

    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[str]:
        try:
            command, source = _resolve_cli_command(self.provider, agent)
            if not command or shutil.which(command) is None:
                info = describe_cli_provider(self.provider, agent)
                yield f"[Gemini CLI 未安装] 未找到可执行命令。当前配置：{info['resolvedCommand'] or '未配置'}，请在联系人详情里填写命令路径，或设置 {info['envName']}。\n\n"
                return

            prompt = _history_to_prompt(messages, agent)
            args = [command, "-p", prompt]
            model = _agent_model(agent)
            if model:
                args.extend(["--model", model])

            code, stdout, stderr = await _run_cli(args)
            if code != 0:
                yield f"[Gemini CLI 错误: {stderr or stdout or f'exit code {code}'}]\n\n"
                return
            try:
                payload = json.loads(stdout)
                yield str(payload.get("result") or payload.get("message") or stdout)
            except json.JSONDecodeError:
                yield stdout
        except Exception as exc:
            import traceback
            traceback.print_exc()
            yield f"[Gemini CLI 异常: {repr(exc)}]\n\n"

    async def test(self, agent: Any) -> AdapterTestResult:
        try:
            command, source = _resolve_cli_command(self.provider, agent)
            if not command or shutil.which(command) is None:
                info = describe_cli_provider(self.provider, agent)
                return AdapterTestResult(False, f"Gemini CLI 未配置可执行命令。当前配置：{info['resolvedCommand'] or '未配置'}。请填写命令路径或设置 {info['envName']}。")
            code, stdout, stderr = await _run_cli([command, "--version"], timeout=15.0)
            if code != 0:
                return AdapterTestResult(False, f"Gemini CLI 命令可见但不可执行（来源：{source}）：{stderr or stdout or f'exit code {code}'}")
            return AdapterTestResult(True, f"Gemini CLI 可用：{(stdout or stderr).strip()}（来源：{source or 'auto'}）")
        except Exception as exc:
            import traceback
            traceback.print_exc()
            return AdapterTestResult(False, f"Gemini CLI 测试异常：{repr(exc)}")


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
    "gemini_cli": GeminiCliAdapter(),
    "openai_compatible": OpenAICompatibleAdapter(
        provider="openai_compatible",
        label="OpenAI-compatible",
        key_name="API Key",
        # vLLM / Ollama / lm-studio / llama.cpp servers commonly run without
        # auth; fall back to the placeholder "EMPTY" key when the user omits
        # one rather than refusing to connect.
        require_api_key=False,
    ),
}


def get_provider_adapter(provider: str) -> AgentAdapter:
    return _ADAPTERS.get(provider, _MOCK_ADAPTER)


def list_supported_providers() -> list[str]:
    return sorted(_ADAPTERS)


async def _stream_with_agent(messages: list[Any], agent: Any) -> AsyncIterator[str]:
    if USE_MOCK:
        adapter = _MOCK_ADAPTER
    else:
        adapter = get_provider_adapter(str(_attr(agent, "provider", "vllm")))
    async for chunk in adapter.stream(messages, agent):
        yield chunk


async def call_llm_stream_for_agent(messages: list[Any], agent: Any) -> AsyncIterator[str]:
    async for chunk in _stream_with_agent(messages, agent):
        yield chunk


async def call_llm_stream(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    agent = get_agent(model_name) or {"name": model_name, "provider": "vllm"}
    async for chunk in _stream_with_agent(messages, agent):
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

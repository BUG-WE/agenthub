"""Unified provider adapters for AgentHub LLM communication."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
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
CODEX_SANDBOX = os.getenv("CODEX_SANDBOX", "workspace-write")
AGENT_CLI_TIMEOUT_SECONDS = float(os.getenv("AGENT_CLI_TIMEOUT_SECONDS", "180"))
AGENTHUB_ROOT = Path(__file__).resolve().parents[2]
AGENTHUB_WORKSPACE_ROOT = AGENTHUB_ROOT / "workspace"
AGENT_CLI_WORKDIR = os.getenv("AGENT_CLI_WORKDIR", "").strip()
AGENTHUB_CLI_FILE_ARTIFACT_LIMIT_BYTES = int(os.getenv("AGENTHUB_CLI_FILE_ARTIFACT_LIMIT_BYTES", "1048576") or 1048576)
_CLI_IGNORED_DIRS = {
    ".git", ".hg", ".svn", ".idea", ".vscode", "node_modules", ".venv", "venv",
    "__pycache__", ".pytest_cache", "dist", "build", ".next", ".vite",
}
_CLI_BINARY_EXTENSIONS = {
    "png", "jpg", "jpeg", "gif", "webp", "ico", "pdf", "zip", "gz", "tar", "7z",
    "doc", "docx", "ppt", "pptx", "xls", "xlsx", "exe", "dll", "so", "dylib",
}
_CLI_CODE_EXTENSIONS = {
    "py", "js", "jsx", "ts", "tsx", "mjs", "cjs", "java", "kt", "scala",
    "c", "h", "cc", "cpp", "hpp", "go", "rs", "rb", "php", "swift", "cs",
    "sh", "bash", "zsh", "ps1", "bat", "cmd", "css", "scss", "json", "xml",
    "yaml", "yml", "toml", "ini", "sql", "md", "markdown", "vue", "svelte",
}
CliFileSnapshot = dict[str, Any]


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


@dataclass(slots=True)
class CliEventDelta:
    id: str
    provider: str
    kind: str
    status: str
    title: str
    detail: str = ""
    command: str = ""
    path: str = ""
    tool: str = ""
    output: str = ""
    duration_ms: int | None = None
    data: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            key: value
            for key, value in {
                "id": self.id,
                "provider": self.provider,
                "kind": self.kind,
                "status": self.status,
                "title": self.title,
                "detail": self.detail,
                "command": self.command,
                "path": self.path,
                "tool": self.tool,
                "output": self.output,
                "duration_ms": self.duration_ms,
                "data": self.data,
            }.items()
            if value not in (None, "")
        }


class AgentAdapter(ABC):
    provider: str
    label: str

    @abstractmethod
    async def stream(self, messages: list[Any], agent: Any) -> AsyncIterator[Any]:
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


def _agent_working_dir(agent: Any) -> str:
    return str(
        _attr(agent, "working_dir", "")
        or _attr(agent, "workingDir", "")
        or _attr(agent, "workspace", "")
        or _attr(agent, "workspace_dir", "")
        or ""
    ).strip()


def _resolve_cli_workdir(agent: Any | None = None) -> str:
    def default_workspace() -> str:
        try:
            AGENTHUB_WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
            return str(AGENTHUB_WORKSPACE_ROOT)
        except OSError:
            return str(AGENTHUB_ROOT)

    raw = _agent_working_dir(agent or {}) or AGENT_CLI_WORKDIR
    if not raw:
        return default_workspace()
    expanded = os.path.abspath(os.path.expandvars(os.path.expanduser(raw)))
    return expanded if os.path.isdir(expanded) else default_workspace()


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


def _cli_execution_prompt(messages: list[Any], agent: Any, provider: str, workdir: str) -> str:
    base = _history_to_prompt(messages, agent)
    if provider != "codex_cli":
        return base
    instructions = (
        "AgentHub CLI execution contract:\n"
        f"- Work in this workspace: {workdir}\n"
        "- For deliverables such as webpages, code, documents, or games, create or edit real files in the workspace instead of only replying with code.\n"
        "- Before doing file work, briefly state the concrete next action in user-visible text.\n"
        "- Use shell/file tools when inspecting or writing files so AgentHub can show the execution transcript.\n"
        "- Keep the final answer concise and mention the created or changed filenames.\n"
        "- Do not reveal private hidden reasoning; only show actionable progress, commands, and results.\n"
        "AgentHub CLI 执行约定：需要交付网页、代码、文档或小游戏时，请在 workspace 中创建/修改真实文件；先简短说明下一步，再使用命令/文件操作完成，最后只总结文件名。"
    )
    return f"{instructions}\n\n{base}".strip()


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
    text = re.sub(
        r'^\s*成功\s*[:：].*(?:PID\s+\d+|The process with PID\s+\d+).*$',
        '',
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    # Remove empty lines created by the above
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _cli_relative_path(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def _snapshot_workspace(root: str | None) -> dict[str, CliFileSnapshot]:
    if not root:
        return {}
    base = Path(root)
    if not base.exists() or not base.is_dir():
        return {}
    snapshot: dict[str, CliFileSnapshot] = {}
    for path in base.rglob("*"):
        try:
            if not path.is_file():
                continue
            relative = _cli_relative_path(base, path)
            parts = set(Path(relative).parts)
            if parts & _CLI_IGNORED_DIRS:
                continue
            stat = path.stat()
            if stat.st_size > AGENTHUB_CLI_FILE_ARTIFACT_LIMIT_BYTES:
                continue
            data = path.read_bytes()
            digest = hashlib.sha1(data).hexdigest()
            entry: CliFileSnapshot = {
                "mtime_ns": int(stat.st_mtime_ns),
                "size": int(stat.st_size),
                "digest": digest,
            }
            try:
                entry["content"] = data.decode("utf-8")
            except UnicodeDecodeError:
                pass
            snapshot[relative] = entry
        except OSError:
            continue
    return snapshot


def _line_delta_stats(before: str, after: str) -> dict[str, int]:
    import difflib

    additions = 0
    deletions = 0
    for line in difflib.ndiff((before or "").splitlines(), (after or "").splitlines()):
        if line.startswith("+ "):
            additions += 1
        elif line.startswith("- "):
            deletions += 1
    return {"additions": additions, "deletions": deletions}


def _cli_file_language(filename: str) -> str:
    name = (filename or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else name
    aliases = {
        "py": "python",
        "js": "javascript",
        "jsx": "jsx",
        "ts": "typescript",
        "tsx": "tsx",
        "md": "markdown",
        "html": "html",
        "htm": "html",
        "css": "css",
        "json": "json",
        "yml": "yaml",
    }
    return aliases.get(ext, ext if ext else "text")


def _cli_artifact_type(filename: str, text: str, binary: bool) -> str:
    if binary:
        return "file"
    name = (filename or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else name
    head = (text or "")[:512].lstrip().lower()
    if ext in {"html", "htm", "xhtml"} or head.startswith("<!doctype html") or head.startswith("<html") or "<body" in head:
        return "html"
    if ext in {"diff", "patch"}:
        return "diff"
    if ext in _CLI_CODE_EXTENSIONS:
        return "code"
    return "file"


def _read_cli_artifact_file(path: Path) -> tuple[str, bool, str]:
    ext = path.suffix.lower().lstrip(".")
    data = path.read_bytes()
    if ext in _CLI_BINARY_EXTENSIONS:
        return base64.b64encode(data).decode("ascii"), True, "base64"
    try:
        return data.decode("utf-8"), False, ""
    except UnicodeDecodeError:
        return base64.b64encode(data).decode("ascii"), True, "base64"


def _workspace_change_events(
    *,
    root: str | None,
    before: dict[str, CliFileSnapshot],
    provider: str,
    start_index: int,
    status: str = "completed",
    include_artifacts: bool = True,
) -> tuple[list[CliEventDelta], list[dict[str, Any]], dict[str, CliFileSnapshot]]:
    if not root:
        return [], [], before
    base = Path(root)
    if not base.exists() or not base.is_dir():
        return [], [], before

    after = _snapshot_workspace(root)
    changed = [
        relative
        for relative, current in after.items()
        if relative not in before or before.get(relative) != current
    ]
    changed.sort(key=lambda item: (0 if item not in before else 1, item))

    events: list[CliEventDelta] = []
    artifacts: list[dict[str, Any]] = []
    for offset, relative in enumerate(changed[:12]):
        path = base / relative
        try:
            content, binary, encoding = _read_cli_artifact_file(path)
        except OSError:
            continue
        if binary:
            stats = {"additions": 0, "deletions": 0}
        elif relative in before and isinstance(before[relative].get("content"), str):
            stats = _line_delta_stats(str(before[relative].get("content") or ""), content)
        else:
            stats = {"additions": len(content.splitlines()), "deletions": 0}
        change_type = "created" if relative not in before else "modified"
        artifact_type = _cli_artifact_type(relative, content if not binary else "", binary)
        artifact: dict[str, Any] = {
            "id": f"cli-{hashlib.sha1(f'{relative}:{after[relative].get('digest', '')}'.encode('utf-8')).hexdigest()[:12]}",
            "type": artifact_type,
            "title": Path(relative).name,
            "filename": relative,
            "language": _cli_file_language(relative),
            "changeType": change_type,
            **stats,
        }
        if encoding:
            artifact["encoding"] = encoding
            artifact["content"] = content
            artifact["code"] = content
        elif artifact_type == "file":
            artifact["content"] = content
            artifact["code"] = content
        else:
            artifact["code"] = content
        if include_artifacts:
            artifacts.append(artifact)
        events.append(
            CliEventDelta(
                id=f"{provider}-workspace-{hashlib.sha1(relative.encode('utf-8')).hexdigest()[:10]}",
                provider=provider,
                kind="file",
                status=status,
                title=relative,
                path=relative,
                detail="created" if change_type == "created" else "modified",
                data={
                    "changeType": change_type,
                    "artifact": artifact,
                    "additions": stats["additions"],
                    "deletions": stats["deletions"],
                },
            )
        )
    if len(changed) > 12:
        events.append(
            CliEventDelta(
                id=f"{provider}-workspace-more",
                provider=provider,
                kind="file",
                status=status,
                title=f"+{len(changed) - 12} more files",
                detail="workspace changes truncated",
            )
        )
    return events, artifacts, after


def _artifact_fence_from_cli_files(artifacts: list[dict[str, Any]]) -> str:
    if not artifacts:
        return ""
    payload: dict[str, Any] = {"artifacts": artifacts}
    html = next((item for item in artifacts if item.get("type") == "html"), None)
    if html:
        payload["deployment"] = {
            "status": "ready",
            "inline": True,
            "artifactId": html.get("id"),
            "artifactTitle": html.get("title") or html.get("filename"),
            "artifact": html,
        }
    return "\n\n```agenthub-artifact\n" + json.dumps(payload, ensure_ascii=False) + "\n```"


def _trim_event_text(value: Any, limit: int = 600) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _event_id(provider: str, kind: str, title: str, index: int) -> str:
    digest = hashlib.sha1(f"{provider}:{kind}:{title}:{index}".encode("utf-8")).hexdigest()[:10]
    return f"{provider}-{index}-{digest}"


def _stable_cli_event_id(payload: dict[str, Any], *, provider: str, kind: str, title: str, index: int) -> str:
    raw = _first_string(
        payload.get("id"),
        payload.get("item_id"),
        payload.get("tool_call_id"),
        payload.get("call_id"),
        _nested(payload, "item", "id"),
        _nested(payload, "msg", "id"),
        _nested(payload, "tool_call", "id"),
        _nested(payload, "call", "id"),
    )
    if raw:
        digest = hashlib.sha1(f"{provider}:{raw}".encode("utf-8")).hexdigest()[:10]
        return f"{provider}-{digest}"
    return _event_id(provider, kind, title, index)


def _first_string(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _nested(source: dict[str, Any], *path: str) -> Any:
    value: Any = source
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _event_item(payload: dict[str, Any]) -> dict[str, Any]:
    item = payload.get("item")
    return item if isinstance(item, dict) else {}


def _event_msg(payload: dict[str, Any]) -> dict[str, Any]:
    msg = payload.get("msg")
    return msg if isinstance(msg, dict) else {}


def _event_item_type(payload: dict[str, Any]) -> str:
    return str(_event_item(payload).get("type") or "").lower()


def _event_msg_type(payload: dict[str, Any]) -> str:
    return str(_event_msg(payload).get("type") or "").lower()


def _stringify_json(value: Any, limit: int = 600) -> str:
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, str):
        return _trim_event_text(value, limit)
    try:
        return _trim_event_text(json.dumps(value, ensure_ascii=False), limit)
    except TypeError:
        return _trim_event_text(value, limit)


def _extract_text_from_json_event(payload: dict[str, Any]) -> str:
    candidates = [
        payload.get("result"),
        payload.get("response"),
        payload.get("message"),
        payload.get("text"),
        payload.get("content"),
        _nested(payload, "event", "delta", "text"),
        _nested(payload, "event", "delta", "content"),
        _nested(payload, "delta", "text"),
        _nested(payload, "delta", "content"),
        _nested(payload, "message", "content"),
        _nested(payload, "assistant", "content"),
        _nested(payload, "msg", "content"),
        _nested(payload, "msg", "message"),
        _nested(payload, "item", "text"),
        _nested(payload, "item", "response"),
    ]
    for value in candidates:
        if isinstance(value, str) and value:
            return value
    message = payload.get("message")
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text") or item.get("content") or ""))
            return "".join(parts)
    return ""


def _extract_reasoning_from_json_event(payload: dict[str, Any]) -> str:
    candidates = [
        payload.get("reasoning"),
        payload.get("thinking"),
        payload.get("analysis"),
        _nested(payload, "event", "delta", "thinking"),
        _nested(payload, "event", "delta", "reasoning"),
        _nested(payload, "delta", "reasoning"),
        _nested(payload, "delta", "thinking"),
        _nested(payload, "message", "reasoning"),
        _nested(payload, "msg", "reasoning"),
        _nested(payload, "item", "text"),
    ]
    for value in candidates:
        if isinstance(value, str) and value:
            return value
    return ""


def _json_event_tool_name(payload: dict[str, Any]) -> str:
    return _first_string(
        payload.get("tool"),
        payload.get("tool_name"),
        payload.get("name"),
        _nested(payload, "tool", "name"),
        _nested(payload, "toolCall", "name"),
        _nested(payload, "tool_call", "name"),
        _nested(payload, "function", "name"),
        _nested(payload, "msg", "tool"),
        _nested(payload, "msg", "name"),
        _nested(payload, "item", "tool_name"),
        _nested(payload, "item", "tool"),
        _nested(payload, "item", "name"),
    )


def _json_event_command(payload: dict[str, Any]) -> str:
    return _first_string(
        payload.get("command"),
        payload.get("cmd"),
        _nested(payload, "command", "cmd"),
        _nested(payload, "exec", "cmd"),
        _nested(payload, "call", "command"),
        _nested(payload, "msg", "command"),
        _nested(payload, "item", "command"),
    )


def _json_event_path(payload: dict[str, Any]) -> str:
    return _first_string(
        payload.get("path"),
        payload.get("file"),
        payload.get("filename"),
        payload.get("file_path"),
        _nested(payload, "file", "path"),
        _nested(payload, "patch", "path"),
        _nested(payload, "msg", "path"),
        _nested(payload, "msg", "file"),
        _nested(payload, "item", "path"),
    )


def _json_event_status(payload: dict[str, Any]) -> str:
    event_type = str(payload.get("type") or payload.get("event") or payload.get("kind") or "").lower()
    raw = str(
        payload.get("status")
        or payload.get("state")
        or payload.get("outcome")
        or _nested(payload, "msg", "status")
        or _nested(payload, "item", "status")
        or ""
    ).lower()
    combined = f"{event_type} {raw}"
    if any(token in combined for token in ("fail", "error", "denied", "cancel")):
        return "failed"
    if any(token in combined for token in ("complete", "success", "done", "finished")):
        return "completed"
    return "running"


def _json_event_summary(payload: dict[str, Any]) -> str:
    item = _event_item(payload)
    msg = _event_msg(payload)
    return _first_string(
        payload.get("summary"),
        payload.get("detail"),
        payload.get("title"),
        _nested(payload, "message", "summary"),
        _nested(payload, "message", "content"),
        msg.get("summary"),
        msg.get("message"),
        msg.get("content"),
        item.get("summary"),
        item.get("message"),
        item.get("text"),
    )


def _json_event_output(payload: dict[str, Any]) -> str:
    item = _event_item(payload)
    msg = _event_msg(payload)
    return _stringify_json(
        msg.get("output")
        or msg.get("stdout")
        or msg.get("stderr")
        or item.get("output")
        or item.get("stdout")
        or item.get("stderr")
        or payload.get("output")
        or payload.get("stdout")
        or payload.get("stderr"),
        limit=2400,
    )


def _json_event_is_hidden_lifecycle(event_type: str) -> bool:
    if not event_type:
        return False
    hidden = {
        "thread.started",
        "thread.updated",
        "thread.completed",
        "session.started",
        "session.updated",
        "session.completed",
        "turn.started",
        "turn.completed",
        "turn.updated",
        "response.started",
        "response.completed",
    }
    if event_type in hidden:
        return True
    return event_type.startswith(("thread.", "session.", "turn.")) and not any(
        token in event_type for token in ("fail", "error", "cancel")
    )


def _normalize_cli_json_event(payload: dict[str, Any], *, provider: str, index: int) -> tuple[str, CliEventDelta | None]:
    event_type = str(payload.get("type") or payload.get("event") or payload.get("kind") or "").lower()
    item_type = _event_item_type(payload)
    msg_type = _event_msg_type(payload)
    item = _event_item(payload)
    msg = _event_msg(payload)
    text = _extract_text_from_json_event(payload)
    reasoning = _extract_reasoning_from_json_event(payload)

    if _json_event_is_hidden_lifecycle(event_type):
        return "", None

    if (item_type == "agent_message" or msg_type in {"agent_message", "assistant_message"}) and text:
        return text, None
    if (item_type == "reasoning" or msg_type == "reasoning") and reasoning:
        title = _trim_event_text(reasoning, 220)
        return "", CliEventDelta(
            id=_stable_cli_event_id(payload, provider=provider, kind="thought", title=title, index=index),
            provider=provider,
            kind="thought",
            status=_json_event_status(payload),
            title=title,
            detail=_trim_event_text(reasoning, 1200),
            data={"type": event_type} if event_type else None,
        )
    if reasoning and not text and item_type not in {"command_execution", "file_change", "mcp_tool_call", "tool_call"} and msg_type not in {"command_execution", "file_change", "mcp_tool_call", "tool_call"}:
        title = _trim_event_text(reasoning, 220)
        return "", CliEventDelta(
            id=_stable_cli_event_id(payload, provider=provider, kind="thought", title=title, index=index),
            provider=provider,
            kind="thought",
            status=_json_event_status(payload),
            title=title,
            detail=_trim_event_text(reasoning, 1200),
            data={"type": event_type} if event_type else None,
        )
    if text and event_type in {"assistant_message", "message", "content", "text", "response", "result", "agent_message"}:
        return text, None

    tool = _json_event_tool_name(payload)
    command = _json_event_command(payload)
    path = _json_event_path(payload)
    status = _json_event_status(payload)

    kind = "log"
    title = ""
    detail = ""
    if item_type in {"mcp_tool_call", "tool_call"} or msg_type in {"mcp_tool_call", "tool_call"} or "tool" in event_type or tool:
        kind = "tool"
        title = tool or "tool"
        detail = _stringify_json(msg.get("arguments") or msg.get("input") or item.get("arguments") or item.get("input") or payload.get("arguments") or payload.get("input") or payload.get("params"))
    elif item_type == "command_execution" or msg_type == "command_execution" or "exec" in event_type or "command" in event_type or command:
        kind = "command"
        title = command or "command"
        detail = _json_event_output(payload)
    elif item_type == "file_change" or msg_type == "file_change" or "patch" in event_type or "file" in event_type or "edit" in event_type or path:
        kind = "file"
        title = path or payload.get("title") or "file"
        detail = _stringify_json(msg.get("diff") or msg.get("change") or msg.get("summary") or item.get("diff") or item.get("change") or item.get("summary") or payload.get("diff") or payload.get("change") or payload.get("summary"))
    elif "task" in event_type or "turn" in event_type or "session" in event_type:
        kind = "task"
        title = _first_string(payload.get("title"), payload.get("message"), event_type) or "task"
        detail = _stringify_json(payload.get("summary") or payload.get("detail"))
    elif payload.get("error"):
        kind = "error"
        status = "failed"
        title = "error"
        detail = _stringify_json(payload.get("error"))
    else:
        title = _first_string(payload.get("title"), payload.get("message"), event_type) or "event"
        detail = _stringify_json(payload)

    if text and kind != "log":
        detail = detail or _trim_event_text(text)

    return "", CliEventDelta(
        id=_stable_cli_event_id(payload, provider=provider, kind=kind, title=title, index=index),
        provider=provider,
        kind=kind,
        status=status,
        title=_trim_event_text(title, 160),
        detail=detail,
        command=_trim_event_text(command, 240),
        path=_trim_event_text(path, 240),
        tool=_trim_event_text(tool, 160),
        output=detail if kind == "command" else "",
        data={
            key: value
            for key, value in {
                "type": event_type,
                "summary": _trim_event_text(_json_event_summary(payload), 600),
            }.items()
            if value
        } or None,
    )


def _cli_line_outputs(
    text: str,
    *,
    stream_name: str,
    provider: str,
    index: int,
    json_mode: bool,
) -> tuple[list[Any], int, bool]:
    stripped = text.strip()
    if not stripped:
        return [], index, json_mode
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            content, event = _normalize_cli_json_event(payload, provider=provider, index=index)
            outputs: list[Any] = []
            if event:
                outputs.append(event)
            if content:
                outputs.append(content)
            return outputs, index + 1, True

    if stream_name == "stderr" or json_mode:
        status = "failed" if stream_name == "stderr" and any(word in stripped.lower() for word in ("error", "failed", "panic")) else "running"
        return [
            CliEventDelta(
                id=_event_id(provider, stream_name, stripped, index),
                provider=provider,
                kind="stderr" if stream_name == "stderr" else "log",
                status=status,
                title=stream_name,
                detail=_trim_event_text(stripped),
            )
        ], index + 1, json_mode

    return [text], index, json_mode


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


async def _stream_cli(
    args: list[str],
    *,
    provider: str,
    timeout: float = AGENT_CLI_TIMEOUT_SECONDS,
    input_text: str | None = None,
    cwd: str | None = None,
) -> AsyncIterator[Any]:
    executable = shutil.which(args[0]) or args[0]
    input_bytes = input_text.encode("utf-8") if input_text is not None else None
    working_dir = cwd or str(AGENTHUB_ROOT)
    started_at = time.monotonic()
    workspace_before = _snapshot_workspace(working_dir)
    progress_workspace_before = dict(workspace_before)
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
            cwd=working_dir,
        )
    except (NotImplementedError, RuntimeError):
        async for item in _stream_cli_threaded(
            [executable, *args[1:]],
            provider=provider,
            timeout=timeout,
            input_bytes=input_bytes,
            env=env,
            cwd=working_dir,
        ):
            yield item
        return
    except FileNotFoundError:
        yield CliEventDelta(_event_id(provider, "error", args[0], 0), provider, "error", "failed", args[0], f"command not found: {args[0]}")
        yield f"[{provider} command not found: {args[0]}]\n\n"
        return
    except OSError as exc:
        yield CliEventDelta(_event_id(provider, "error", args[0], 0), provider, "error", "failed", args[0], str(exc))
        yield f"[{provider} command failed to start: {exc}]\n\n"
        return

    lifecycle_event_id = _event_id(provider, "task", "lifecycle", 0)
    yield CliEventDelta(
        lifecycle_event_id,
        provider,
        "task",
        "running",
        "started",
        "CLI process started",
        data={"cwd": working_dir},
    )

    if input_bytes is not None and process.stdin is not None:
        process.stdin.write(input_bytes)
        await process.stdin.drain()
        process.stdin.close()

    queue: asyncio.Queue[tuple[str, bytes | None]] = asyncio.Queue()

    async def pump(reader: asyncio.StreamReader | None, name: str) -> None:
        if reader is None:
            await queue.put((name, None))
            return
        while True:
            line = await reader.readline()
            if not line:
                break
            await queue.put((name, line))
        await queue.put((name, None))

    stdout_task = asyncio.create_task(pump(process.stdout, "stdout"))
    stderr_task = asyncio.create_task(pump(process.stderr, "stderr"))
    finished = {"stdout": False, "stderr": False}
    index = 1
    json_mode = False
    last_workspace_poll = time.monotonic()

    try:
        while not all(finished.values()):
            try:
                stream_name, line = await asyncio.wait_for(queue.get(), timeout=min(timeout, 1.0))
            except TimeoutError:
                if time.monotonic() - started_at >= timeout:
                    process.kill()
                    await process.wait()
                    yield CliEventDelta(_event_id(provider, "error", "timeout", index), provider, "error", "failed", "timeout", f"command exceeded {timeout:.0f}s")
                    yield f"[{provider} timeout: command exceeded {timeout:.0f}s]\n\n"
                    return
                if time.monotonic() - last_workspace_poll >= 1.0:
                    workspace_events, _artifacts, progress_workspace_before = _workspace_change_events(
                        root=working_dir,
                        before=progress_workspace_before,
                        provider=provider,
                        start_index=index,
                        status="running",
                        include_artifacts=False,
                    )
                    for event in workspace_events:
                        yield event
                    last_workspace_poll = time.monotonic()
                continue

            if line is None:
                finished[stream_name] = True
                continue

            text = _clean_cli_output(_decode_output(line))
            if not text:
                continue
            outputs, index, json_mode = _cli_line_outputs(
                text,
                stream_name=stream_name,
                provider=provider,
                index=index,
                json_mode=json_mode,
            )
            for output in outputs:
                yield output

        return_code = await process.wait()
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    finally:
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

    workspace_events, workspace_artifacts, workspace_before = _workspace_change_events(
        root=working_dir,
        before=workspace_before,
        provider=provider,
        start_index=index,
    )
    for event in workspace_events:
        yield event
    artifact_fence = _artifact_fence_from_cli_files(workspace_artifacts)
    if artifact_fence:
        yield artifact_fence

    final_status = "completed" if int(return_code or 0) == 0 else "failed"
    yield CliEventDelta(
        id=lifecycle_event_id,
        provider=provider,
        kind="task",
        status=final_status,
        title="finished",
        detail=f"exit code {int(return_code or 0)}",
        duration_ms=int((time.monotonic() - started_at) * 1000),
        data={"cwd": working_dir},
    )
    if int(return_code or 0) != 0:
        yield f"[{provider} exited with code {int(return_code or 0)}]\n\n"


async def _stream_cli_threaded(
    args: list[str],
    *,
    provider: str,
    timeout: float,
    input_bytes: bytes | None,
    env: dict[str, str],
    cwd: str | None = None,
) -> AsyncIterator[Any]:
    import subprocess
    import threading

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, bytes | None]] = asyncio.Queue()
    lifecycle_event_id = _event_id(provider, "task", "lifecycle", 0)
    working_dir = cwd or str(AGENTHUB_ROOT)
    started_at = time.monotonic()
    workspace_before = _snapshot_workspace(working_dir)
    progress_workspace_before = dict(workspace_before)

    try:
        process = subprocess.Popen(
            args,
            stdin=subprocess.PIPE if input_bytes is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=working_dir,
        )
    except FileNotFoundError:
        yield CliEventDelta(_event_id(provider, "error", args[0], 0), provider, "error", "failed", args[0], f"command not found: {args[0]}")
        yield f"[{provider} command not found: {args[0]}]\n\n"
        return
    except OSError as exc:
        yield CliEventDelta(_event_id(provider, "error", args[0], 0), provider, "error", "failed", args[0], str(exc))
        yield f"[{provider} command failed to start: {exc}]\n\n"
        return

    yield CliEventDelta(
        lifecycle_event_id,
        provider,
        "task",
        "running",
        "started",
        "CLI process started",
        data={"cwd": working_dir},
    )

    def put(item: tuple[str, bytes | None]) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, item)

    def pump(reader: Any, name: str) -> None:
        try:
            if reader is not None:
                for line in iter(reader.readline, b""):
                    put((name, line))
        finally:
            put((name, None))

    stdout_thread = threading.Thread(target=pump, args=(process.stdout, "stdout"), daemon=True)
    stderr_thread = threading.Thread(target=pump, args=(process.stderr, "stderr"), daemon=True)
    stdout_thread.start()
    stderr_thread.start()

    if input_bytes is not None and process.stdin is not None:
        def write_stdin() -> None:
            try:
                process.stdin.write(input_bytes)
                process.stdin.flush()
            finally:
                process.stdin.close()

        threading.Thread(target=write_stdin, daemon=True).start()

    finished = {"stdout": False, "stderr": False}
    index = 1
    json_mode = False
    last_workspace_poll = time.monotonic()

    while not all(finished.values()):
        try:
            stream_name, line = await asyncio.wait_for(queue.get(), timeout=min(timeout, 1.0))
        except TimeoutError:
            if time.monotonic() - started_at >= timeout:
                process.kill()
                await asyncio.to_thread(process.wait)
                yield CliEventDelta(_event_id(provider, "error", "timeout", index), provider, "error", "failed", "timeout", f"command exceeded {timeout:.0f}s")
                yield f"[{provider} timeout: command exceeded {timeout:.0f}s]\n\n"
                return
            if time.monotonic() - last_workspace_poll >= 1.0:
                workspace_events, _artifacts, progress_workspace_before = _workspace_change_events(
                    root=working_dir,
                    before=progress_workspace_before,
                    provider=provider,
                    start_index=index,
                    status="running",
                    include_artifacts=False,
                )
                for event in workspace_events:
                    yield event
                last_workspace_poll = time.monotonic()
            continue

        if line is None:
            finished[stream_name] = True
            continue

        text = _clean_cli_output(_decode_output(line))
        if not text:
            continue
        outputs, index, json_mode = _cli_line_outputs(
            text,
            stream_name=stream_name,
            provider=provider,
            index=index,
            json_mode=json_mode,
        )
        for output in outputs:
            yield output

    return_code = await asyncio.to_thread(process.wait)
    workspace_events, workspace_artifacts, workspace_before = _workspace_change_events(
        root=working_dir,
        before=workspace_before,
        provider=provider,
        start_index=index,
    )
    for event in workspace_events:
        yield event
    artifact_fence = _artifact_fence_from_cli_files(workspace_artifacts)
    if artifact_fence:
        yield artifact_fence

    final_status = "completed" if int(return_code or 0) == 0 else "failed"
    yield CliEventDelta(
        id=lifecycle_event_id,
        provider=provider,
        kind="task",
        status=final_status,
        title="finished",
        detail=f"exit code {int(return_code or 0)}",
        duration_ms=int((time.monotonic() - started_at) * 1000),
        data={"cwd": working_dir},
    )
    if int(return_code or 0) != 0:
        yield f"[{provider} exited with code {int(return_code or 0)}]\n\n"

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
        args = [
            command,
            "-p",
            prompt,
            "--output-format",
            "stream-json",
            "--include-partial-messages",
            "--verbose",
            "--max-turns",
            CLAUDE_CODE_MAX_TURNS,
        ]
        model = _agent_model(agent)
        if model:
            args.extend(["--model", model])

        async for item in _stream_cli(args, provider=self.provider, cwd=_resolve_cli_workdir(agent)):
            yield item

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

        workdir = _resolve_cli_workdir(agent)
        prompt = _cli_execution_prompt(messages, agent, self.provider, workdir)
        args = [
            command,
            "exec",
            "--json",
            "--sandbox",
            CODEX_SANDBOX,
            "--skip-git-repo-check",
            "-C",
            workdir,
            "-",
        ]
        async for item in _stream_cli(args, provider=self.provider, input_text=prompt, cwd=workdir):
            yield item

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
            args = [command, "-p", prompt, "--output-format", "json"]
            model = _agent_model(agent)
            if model:
                args.extend(["--model", model])

            async for item in _stream_cli(args, provider=self.provider, cwd=_resolve_cli_workdir(agent)):
                yield item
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

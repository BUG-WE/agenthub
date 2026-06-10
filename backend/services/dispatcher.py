from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.openai_adapter import CliEventDelta, ToolCallDelta
from ..adapters.openai_adapter import call_llm_stream, call_llm_stream_for_agent
from ..agents.registry import (
    LEGACY_ORCHESTRATOR_SYSTEM_PROMPT,
    LEGACY_V1_FULL_TOOLSET,
    agent_meta_from_custom,
    default_agenthub_tools_for_provider,
    get_agent,
    list_group_agents,
)
from ..database import AsyncSessionLocal
from ..models import AppSetting, ChatMessage, ChatSession, CustomAgent, ToolCall
from ..schemas import avatar_for_sender, serialize_message
from .artifacts import ARTIFACT_SYSTEM_PROMPT, content_with_artifact_context, extract_thinking, parse_agent_output, stream_agent_output
from .pm.compat import parse_plan_json, parse_task_graph_json
from .pm.executor import (
    EMPTY_PROVIDER_RESPONSE_ERROR,
    EMPTY_REPLY_MESSAGE,
    EMPTY_REPLY_RETRY_PROMPT,
    TaskResult,
    TaskStatus,
    build_worker_prompt,
)
from .pm.flags import use_pm_scheduler
from .pm.prompts.router import build_router_messages, build_router_system_prompt
from .pm.prompts.task_graph import build_task_graph_messages, build_task_graph_system_prompt
from .pm.scheduler import PMScheduler, build_final_summary_note, build_plan_analysis_note
from .pm.schema import Strategy, Task, TaskGraph, TaskPlan
from .pm.validator import ValidationError as PMValidationError
from .pm.validator import validate_plan, validate_task_graph
from .model_capabilities import infer_model_capabilities
from .tools import ToolContext, ToolError, ToolExecutor, ToolInvocation, ToolResult, build_default_registry


class BroadcastManager(Protocol):
    async def broadcast_session(self, session_id: int, payload: dict[str, Any]) -> None: ...


# Prefixes that strongly signal the model is in "implicit thinking" mode
# (template pre-emitted `<think>`). When we see them at the start of a stream
# we route every chunk into reasoning until `</think>` actually arrives.
_IMPLICIT_THINKING_PREFIXES: tuple[str, ...] = (
    "thinking process",
    "<think>",
    "let me think",
    "let me analyze",
    "let me first",
    "first, let me",
    "first, i",
    "first i need",
    "analysis:",
    "analyzing",
    "好的，让我",
    "让我分析",
    "让我先",
    "首先，",
    "思考：",
    "思考过程",
)

_MENTION_ALL_ALIASES = {"all", "ALL", "All", "全员", "所有人", "大家"}
AGENT_OVERRIDES_KEY = "agent_overrides"
_PM_CONTEXT_MESSAGE_LIMIT = 4
_PM_CONTEXT_CHAR_LIMIT = 500
_PM_CONTEXT_TOTAL_CHAR_LIMIT = 2400
_PINNED_CONTEXT_MESSAGE_LIMIT = 12
_PINNED_CONTEXT_CHAR_LIMIT = 900
_PINNED_CONTEXT_TOTAL_CHAR_LIMIT = 6000
_LEGACY_FALLBACK_MESSAGE_LIMIT = 4
_LEGACY_FALLBACK_CHAR_LIMIT = 800
_LEGACY_FALLBACK_TOTAL_CHAR_LIMIT = 3200
_STREAM_DB_CHECKPOINT_SECONDS = 0.4
_STREAM_DB_CHECKPOINT_CHARS = 512
_TOOL_MAX_ROUNDS = 3
_TOOL_MAX_CALLS_PER_MESSAGE = 6
_ARTIFACT_PROTOCOL_MAX_RETRIES = 2
_ARTIFACT_CONTEXT_MARKER = "[AgentHub artifact context]"
_OPENAI_COMPAT_NATIVE_TOOLS = os.getenv("AGENTHUB_ENABLE_OPENAI_COMPAT_TOOLS", "false").lower() in ("1", "true", "yes")
_TOOL_FENCE_RE = re.compile(r"```agenthub-tool-call\s*\n(?P<body>.*?)```", re.DOTALL | re.IGNORECASE)
_TOOL_BRACKET_RE = re.compile(
    r"\[\s*agenthub-tool-call\s*\](?P<body>.*?)\[\s*/\s*agenthub-tool-call\s*\]",
    re.DOTALL | re.IGNORECASE,
)
_ARTIFACT_EDIT_INTENT_RE = re.compile(
    r"(modify|update|change|edit|fix|repair|optimi[sz]e|faster|slower|speed|color|"
    r"\u4fee\u6539|\u8c03\u6574|\u66f4\u65b0|\u4f18\u5316|\u4fee\u590d|"
    r"\u63d0\u9ad8|\u964d\u4f4e|\u52a0\u5feb|\u53d8\u66f4|\u6362|\u6539|"
    r"\u5220\u9664|\u589e\u52a0|\u901f\u5ea6|\u989c\u8272)",
    re.IGNORECASE,
)
_NEW_ARTIFACT_REQUEST_RE = re.compile(
    r"(new file|separate version|another|from scratch|"
    r"\u65b0\u5efa|\u53e6\u5b58|\u65b0\u7248\u672c|\u53e6\u4e00\u4e2a|"
    r"\u518d\u505a\u4e00\u4e2a|\u72ec\u7acb)",
    re.IGNORECASE,
)
_ARTIFACT_PROMISE_RE = re.compile(
    r"((?:below|here)\s+is.{0,60}(?:complete|full|updated).{0,40}(?:code|html|file)|"
    r"(?:complete|full|updated).{0,40}(?:code|html|file)\s*[:：]?\s*$|"
    r"(?:\u4ee5\u4e0b|\u4e0b\u9762)\u662f.{0,80}(?:\u5b8c\u6574|\u5168\u90e8).{0,40}(?:\u4ee3\u7801|html|HTML|\u6587\u4ef6)|"
    r"(?:\u66f4\u65b0\u540e|\u4fee\u6539\u540e).{0,60}(?:\u5b8c\u6574|\u5168\u90e8).{0,40}(?:\u4ee3\u7801|html|HTML|\u6587\u4ef6)|"
    r"(?:\u5b8c\u6574|\u5168\u90e8).{0,40}(?:\u4ee3\u7801|html|HTML|\u6587\u4ef6)\s*[:：]\s*$)",
    re.IGNORECASE,
)
_ARTIFACT_PROTOCOL_FAILED_ERROR = "\u4ea7\u7269\u8f93\u51fa\u7f3a\u5931\u6216\u88ab\u622a\u65ad"
_ARTIFACT_PROTOCOL_FAILED_MESSAGE = (
    "\u751f\u6210\u88ab\u622a\u65ad\u6216\u672a\u6309\u4ea7\u7269\u534f\u8bae\u8f93\u51fa\uff0c"
    "\u672a\u751f\u6210\u53ef\u9884\u89c8\u4ea7\u7269\u3002\u8bf7\u91cd\u8bd5\uff0c"
    "\u6216\u8ba9\u6211\u7ee7\u7eed\u751f\u6210\u5b8c\u6574\u4ee3\u7801\u3002"
)
_EMPTY_PROVIDER_RESPONSE_MESSAGE = "Provider returned an empty response. Please retry this task."
_PROVIDER_ERROR_MARKERS = (
    " API 错误:",
    " API 閿欒:",
    " 配置错误",
    " 閰嶇疆閿欒",
    " CLI 错误:",
    " CLI 閿欒:",
    "未安装",
    "鏈畨瑁",
    "未配置",
    "鏈厤缃",
    "BadRequestError",
    "Error code:",
    "timeout:",
    "command exceeded",
    "exited with code",
)
_TOOL_SYSTEM_PROMPT_TEMPLATE = """AgentHub tool protocol.

You may call tools when they help produce or inspect AgentHub session artifacts.
Preferred path for providers that support native tool calling: use the supplied function tools.
Fallback path for providers without native tools: emit one fenced block and stop:

```agenthub-tool-call
{"tool":"artifact.read","arguments":{"latest":true}}
```

Create a new Python artifact with artifact.write:

```agenthub-tool-call
{"tool":"artifact.write","arguments":{"type":"code","filename":"calculator.py","language":"python","content":"def add(a, b):\n    return a + b\n"}}
```

Available V1 tool names:
{available_tool_lines}

Use tools only for session-scoped code, webpage, document, presentation, diff, artifact, or message-search work.
V1 tools cannot access local repository files, shell, network, or destructive operations.
For creating or replacing an artifact, use artifact.write exactly. Do not use artifact.create.
When reading or modifying an existing artifact, prefer its exact artifact_id from prior tool results or artifact context. Use filename only as a human-readable fallback.
For follow-up edits via artifact.write, use the exact existing filename from artifact context; do not invent versioned filenames like `*_v2.html`, `new_*.html`, or `updated_*.html` unless the user explicitly asks for a new file or separate version.
Follow-up edits to an existing artifact must produce an updated artifact, not only a changelog or instructions to copy/save/open code.
If artifact context is truncated and has read_hint, you MUST call artifact.read first, stop after the tool-call block, wait for the tool result, then call artifact.write with the complete updated artifact.
Never copy, quote, summarize, or display `[AgentHub artifact context]` or its JSON in the user-facing reply.
{edit_strategy_lines}
User-facing replies should describe the result, not implementation mechanics. Do not mention internal tool names, patch failures, diff fallback, retries, or "failed diff" unless the user explicitly asks for debugging details.
If the requested change is already present, do not simply refuse with "already exists" or "no modification needed"; state that it is already present and offer a concrete incremental option such as changing placement, styling, copy, behavior, or adding a second entry point.
When you mention a filename in prose (for example "save as ..."), it must match the artifact `filename` exactly.
After a tool result is returned, continue with a concise user-facing answer and reference any generated artifact."""


def _edit_strategy_lines(tool_names: list[str]) -> str:
    enabled = set(tool_names)
    lines: list[str] = []
    if "artifact.edit" in enabled:
        line = (
            "For targeted follow-up edits to an existing artifact, prefer artifact.edit with exact "
            "`old_string`/`new_string` replacements copied verbatim from the artifact content "
            "(use the `edits` array for several spots at once). It never suffers line-number drift."
        )
        if "code.diff_apply_to_artifact" in enabled:
            line += " Use code.diff_apply_to_artifact only when you already have a unified diff."
        if "artifact.write" in enabled:
            line += " Use artifact.write for first creation or large rewrites."
        lines.append(line)
    elif "code.diff_apply_to_artifact" in enabled:
        line = (
            "For small follow-up edits to an existing artifact, prefer code.diff_apply_to_artifact with a "
            "unified diff (`---`, `+++`, `@@`) over rewriting the whole file."
        )
        if "artifact.write" in enabled:
            line += " Use artifact.write for first creation, large rewrites, or when a safe patch cannot be formed."
        lines.append(line)
    if "artifact.write" in enabled:
        lines.append(
            "When the user asks for an additional page or file (for example a linked secondary page), create it "
            "with artifact.write under a new filename while keeping the existing artifact unchanged; do not cram "
            "multiple pages into one file."
        )
    return "\n".join(lines)


def _tool_system_prompt(tool_names: list[str]) -> str:
    tool_lines = "\n".join(f"- {name}" for name in tool_names) if tool_names else "- none"
    prompt = _TOOL_SYSTEM_PROMPT_TEMPLATE.replace("{available_tool_lines}", tool_lines)
    return prompt.replace("{edit_strategy_lines}", _edit_strategy_lines(tool_names))
_SIMPLE_GREETING_RE = re.compile(
    r"^\s*(\u4f60\u597d|\u60a8\u597d|\u55e8|\u54c8\u55bd|\u54c8\u5570|\u65e9\u4e0a\u597d|\u4e0b\u5348\u597d|\u665a\u4e0a\u597d|\u5728\u5417|hi|hello|hey|yo)[\s,\u3002\uff0c.!?\uff01\uff1f~\uff5e]*$",
    re.IGNORECASE,
)
_STEP_SPLIT_RE = re.compile(r"\s*(?:->|→|=>|⇒|然后|再|接着|最后|;|；)\s*")
_PARALLEL_INTENT_RE = re.compile(r"(同时|并行|分别|各自|in parallel|concurrently|simultaneously)", re.IGNORECASE)
_FINAL_SUMMARY_RE = re.compile(r"(最后|最终|汇总|总结|总汇|综合|final|summar)", re.IGNORECASE)
_REVIEW_TASK_RE = re.compile(r"(审查|审核|评审|复核|检查|校验|验证|review|audit|inspect|check|critique)", re.IGNORECASE)
_BUILD_TASK_RE = re.compile(r"(设计|生成|写|实现|产出|草拟|create|design|generate|write|build|draft|implement)", re.IGNORECASE)
_UNIT_TEST_TASK_RE = re.compile(r"(单元测试|测试用例|test|unit)", re.IGNORECASE)
_ARCH_TASK_RE = re.compile(r"(架构|可扩展|扩展性|设计评估|architecture|scalab)", re.IGNORECASE)
_ANALYZE_TASK_RE = re.compile(r"(评估|分析|调研|对比|建议|evaluate|assess|analysis|analy)", re.IGNORECASE)
_PERSPECTIVE_PARALLEL_RE = re.compile(
    r"分别从(?P<angles>.+?)(?:三个|3个)?(?:角度|方面|维度)(?P<body>.+?)(?:[，,]\s*最后(?P<final>.+))?$",
    re.IGNORECASE,
)
_CJK_RE = re.compile(r"[\u3400-\u9fff]")


def _clean_agent_tags(tags: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    for tag in tags or []:
        value = str(tag).strip()
        if value and value not in cleaned:
            cleaned.append(value[:32])
    return cleaned[:8]


def _apply_agent_override(agent: Any, override: dict[str, Any] | None) -> Any:
    if not override:
        return agent
    updates: dict[str, Any] = {}
    if "avatar" in override:
        updates["avatar"] = str(override.get("avatar") or getattr(agent, "avatar", ""))
    if "description" in override:
        updates["description"] = str(override.get("description") or "")
    if "tags" in override:
        updates["tags"] = _clean_agent_tags(list(override.get("tags") or []))
    if "model" in override:
        updates["model"] = str(override.get("model") or "")
    if "command_path" in override:
        updates["command_path"] = str(override.get("command_path") or "")
    if "working_dir" in override:
        updates["working_dir"] = str(override.get("working_dir") or "")
    if "system_prompt" in override:
        updates["system_prompt"] = str(override.get("system_prompt") or "")
    if "tool_names" in override:
        value = override.get("tool_names")
        updates["tool_names"] = list(value or []) if value is not None else None
    return replace(agent, **updates)


def _use_pm_scheduler() -> bool:
    return use_pm_scheduler()


def _plan_to_json(plan: TaskPlan) -> str:
    return json.dumps(_plan_to_payload(plan), ensure_ascii=False)


def _plan_to_payload(plan: TaskPlan) -> dict[str, Any]:
    return plan.model_dump(mode="json")


def _graph_to_payload(graph: TaskGraph) -> dict[str, Any]:
    return graph.model_dump(mode="json")


def _set_task_plan_status(payload: dict[str, Any], task_id: str, status: Any, error: str | None) -> None:
    status_value = getattr(status, "value", status)
    for task_payload in payload.get("tasks", []):
        if task_payload.get("id") != task_id:
            continue
        task_payload["status"] = str(status_value)
        if error:
            task_payload["error"] = error
        else:
            task_payload.pop("error", None)
        return


def _agent_with_guided_json(agent: Any, schema: dict[str, Any]) -> Any:
    if agent is None:
        return None
    if isinstance(agent, dict):
        next_agent = dict(agent)
        next_agent["guided_json"] = schema
        return next_agent
    values = {
        "name": getattr(agent, "name"),
        "avatar": getattr(agent, "avatar", ""),
        "description": getattr(agent, "description", ""),
        "tags": getattr(agent, "tags", None),
        "provider": getattr(agent, "provider", "vllm"),
        "model": getattr(agent, "model", ""),
        "system_prompt": getattr(agent, "system_prompt", ""),
        "enabled": getattr(agent, "enabled", True),
        "group_chain": getattr(agent, "group_chain", False),
        "api_base": getattr(agent, "api_base", ""),
        "api_key": getattr(agent, "api_key", ""),
        "command_path": getattr(agent, "command_path", ""),
        "working_dir": getattr(agent, "working_dir", ""),
        "custom": getattr(agent, "custom", False),
        "guided_json": schema,
    }
    return values


def _agent_with_system_prompt(agent: Any, system_prompt: str) -> Any:
    if agent is None:
        return {
            "name": "Orchestrator",
            "avatar": avatar_for_sender("Orchestrator"),
            "provider": "vllm",
            "system_prompt": system_prompt,
        }
    if isinstance(agent, dict):
        next_agent = dict(agent)
        next_agent["system_prompt"] = system_prompt
        return next_agent
    return {
        "name": getattr(agent, "name"),
        "avatar": getattr(agent, "avatar", ""),
        "description": getattr(agent, "description", ""),
        "tags": getattr(agent, "tags", None),
        "provider": getattr(agent, "provider", "vllm"),
        "model": getattr(agent, "model", ""),
        "system_prompt": system_prompt,
        "enabled": getattr(agent, "enabled", True),
        "group_chain": getattr(agent, "group_chain", False),
        "api_base": getattr(agent, "api_base", ""),
        "api_key": getattr(agent, "api_key", ""),
        "command_path": getattr(agent, "command_path", ""),
        "working_dir": getattr(agent, "working_dir", ""),
        "custom": getattr(agent, "custom", False),
    }


def _task_graph_to_unassigned_plan(graph: TaskGraph, assignee: str) -> TaskPlan:
    return TaskPlan(
        version=1,
        strategy=graph.strategy,
        goal=graph.goal,
        tasks=[
            Task(
                id=step.id,
                title=step.title,
                assignee=assignee,
                depends_on=list(step.depends_on),
                done_when=step.done_when,
            )
            for step in graph.steps
        ],
    )


def _plan_shape_differs_from_graph(plan: TaskPlan, graph: TaskGraph) -> bool:
    if plan.version != graph.version or plan.strategy is not graph.strategy or plan.goal != graph.goal:
        return True
    if len(plan.tasks) != len(graph.steps):
        return True
    for task, step in zip(plan.tasks, graph.steps):
        if (
            task.id != step.id
            or task.title != step.title
            or task.depends_on != step.depends_on
            or task.done_when != step.done_when
        ):
            return True
    return False


def _agent_avatar(agent: Any, fallback_name: str) -> str:
    if isinstance(agent, dict):
        return str(agent.get("avatar") or avatar_for_sender(fallback_name))
    return str(getattr(agent, "avatar", "") or avatar_for_sender(fallback_name))


def _trim_prompt_text(content: str, limit: int) -> str:
    text = str(content or "").strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}\n...[truncated]"


def _is_prompt_noise(content: str) -> bool:
    stripped = str(content or "").strip()
    if not stripped:
        return True
    lowered = stripped.lower()
    if lowered.startswith("pm scheduler fallback:"):
        return True
    if "maximum context length" in lowered or "badrequesterror" in lowered:
        return True
    if stripped.startswith("{") and '"tasks"' in stripped and '"strategy"' in stripped:
        return True
    return False


def _is_pinned_prompt_noise(content: str) -> bool:
    stripped = str(content or "").strip()
    if not stripped:
        return True
    lowered = stripped.lower()
    if lowered.startswith("pm scheduler fallback:"):
        return True
    if "maximum context length" in lowered or "badrequesterror" in lowered:
        return True
    return False


def _is_same_user_turn(message: dict[str, Any], user_content: str) -> bool:
    if message.get("role") != "user":
        return False
    normalized = str(user_content or "").strip()
    return bool(normalized) and str(message.get("content") or "").strip() == normalized


def _message_context_key(message: dict[str, Any]) -> tuple[str, Any]:
    stored = message.get("_context_key")
    if isinstance(stored, tuple) and len(stored) == 2:
        return stored
    message_id = message.get("id")
    if message_id is not None:
        return ("id", message_id)
    return (
        "content",
        message.get("role"),
        message.get("sender"),
        str(message.get("content") or ""),
    )


def _context_payload(message: dict[str, Any], content: str) -> dict[str, Any]:
    payload = {
        "role": message.get("role", "assistant"),
        "content": content,
        "sender": message.get("sender") or message.get("role") or "unknown",
        "attachments": message.get("attachments") or [],
        "kind": message.get("kind") or "message",
        "pinned": bool(message.get("pinned")),
        "_context_key": _message_context_key(message),
    }
    if message.get("id") is not None:
        payload["id"] = message.get("id")
    if message.get("pinned_at") is not None:
        payload["pinned_at"] = message.get("pinned_at")
    return payload


def _compact_recent_messages(
    history: list[dict[str, Any]],
    user_content: str,
    *,
    limit: int,
    char_limit: int,
    total_char_limit: int,
    include_synthetic: bool = False,
    exclude_keys: set[tuple[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    compacted: list[dict[str, Any]] = []
    total_chars = 0
    excluded = exclude_keys or set()
    for message in reversed(history):
        if len(compacted) >= limit or total_chars >= total_char_limit:
            break
        if _message_context_key(message) in excluded:
            continue
        if message.get("role") == "system" or _is_same_user_turn(message, user_content):
            continue
        if not include_synthetic and str(message.get("kind") or "message") != "message":
            continue
        content = str(message.get("content") or "")
        if _is_prompt_noise(content):
            continue
        trimmed = _trim_prompt_text(content, min(char_limit, max(0, total_char_limit - total_chars)))
        if not trimmed:
            continue
        total_chars += len(trimmed)
        compacted.append(_context_payload(message, trimmed))
    return list(reversed(compacted))


def _compact_pinned_messages(
    history: list[dict[str, Any]],
    user_content: str,
) -> list[dict[str, Any]]:
    compacted: list[dict[str, Any]] = []
    total_chars = 0
    for message in reversed(history):
        if len(compacted) >= _PINNED_CONTEXT_MESSAGE_LIMIT or total_chars >= _PINNED_CONTEXT_TOTAL_CHAR_LIMIT:
            break
        if not message.get("pinned"):
            continue
        if message.get("role") == "system" or _is_same_user_turn(message, user_content):
            continue
        kind = str(message.get("kind") or "message")
        if kind in {"task_plan", "fallback"}:
            continue
        content = str(message.get("content") or "")
        if _is_pinned_prompt_noise(content):
            continue
        trimmed = _trim_prompt_text(
            content,
            min(_PINNED_CONTEXT_CHAR_LIMIT, max(0, _PINNED_CONTEXT_TOTAL_CHAR_LIMIT - total_chars)),
        )
        if not trimmed:
            continue
        total_chars += len(trimmed)
        compacted.append(_context_payload(message, trimmed))
    return list(reversed(compacted))


def _combine_pinned_and_recent_context(
    history: list[dict[str, Any]],
    user_content: str,
    *,
    recent_limit: int,
    recent_char_limit: int,
    recent_total_char_limit: int,
    include_synthetic_recent: bool = False,
) -> list[dict[str, Any]]:
    pinned = _compact_pinned_messages(history, user_content)
    pinned_keys = {_message_context_key(message) for message in pinned}
    recent = _compact_recent_messages(
        history,
        user_content,
        limit=recent_limit,
        char_limit=recent_char_limit,
        total_char_limit=recent_total_char_limit,
        include_synthetic=include_synthetic_recent,
        exclude_keys=pinned_keys,
    )
    return [*pinned, *recent]


def _format_context_lines(title: str, messages: list[dict[str, Any]]) -> str:
    lines = [title]
    for message in messages:
        sender = str(message.get("sender") or message.get("role") or "unknown")
        content = str(message.get("content") or "").strip()
        if content:
            lines.append(f"- {sender}: {content}")
    return "\n".join(lines)


def _pinned_context_prompt_message(history: list[dict[str, Any]], user_content: str) -> dict[str, Any] | None:
    pinned = _compact_pinned_messages(history, user_content)
    if not pinned:
        return None
    return {
        "role": "user",
        "content": _format_context_lines(
            "[Pinned context]\nThese messages were manually pinned by the user as long-term context anchors.",
            pinned,
        ),
        "sender": "AgentHub",
        "kind": "pinned_context",
    }


def _is_simple_greeting(content: str) -> bool:
    return bool(_SIMPLE_GREETING_RE.match(str(content or "")))


def _prefers_chinese(content: str) -> bool:
    return bool(_CJK_RE.search(str(content or "")))


def _member_names(available_agents: set[str]) -> list[str]:
    return [name for name in sorted(available_agents) if name != "Orchestrator"]


def _pick_member_for_text(text: str, member_names: list[str], fallback: str, avoid: str | None = None) -> str:
    if not member_names:
        return fallback
    candidates = [name for name in member_names if name != avoid] or list(member_names)
    if _REVIEW_TASK_RE.search(text):
        for preferred in ("Codex", "Codex CLI", "Claude"):
            if preferred in candidates:
                return preferred
    if _UNIT_TEST_TASK_RE.search(text):
        for preferred in ("BugWe", "Codex CLI", "Qwen"):
            if preferred in candidates:
                return preferred
    if _ARCH_TASK_RE.search(text):
        for preferred in ("Claude", "Codex", "Qwen"):
            if preferred in candidates:
                return preferred
    if _BUILD_TASK_RE.search(text):
        for preferred in ("BugWe", "Codex CLI", "Qwen"):
            if preferred in candidates:
                return preferred
    return candidates[0]


def _profile_tag_text(profile: dict[str, Any]) -> str:
    return " ".join(str(tag).lower() for tag in list(profile.get("tags") or []))


def _profile_name(profile: dict[str, Any]) -> str:
    return str(profile.get("name") or "").strip()


def _profile_score_for_task(profile: dict[str, Any], task: Task) -> int:
    text = _task_match_text(task).lower()
    tags = _profile_tag_text(profile)
    score = 0
    for token in ("翻译", "中文", "translation", "translate"):
        if token in text and token in tags:
            score += 3
    for token in ("文案", "写作", "copy", "writing"):
        if token in text and token in tags:
            score += 3
    for token in ("代码", "生成", "实现", "code", "implement"):
        if token in text and token in tags:
            score += 3
    for token in ("审查", "审核", "安全", "review", "audit", "security"):
        if token in text and token in tags:
            score += 4
    for token in ("方案", "架构", "设计", "推理", "architecture", "design", "reasoning"):
        if token in text and token in tags:
            score += 3
    if _is_review_like_task(task) and ("审查" in tags or "review" in tags or "audit" in tags):
        score += 2
    return score


def _task_match_text(task: Task) -> str:
    return f"{task.title}\n{task.done_when}"


def _is_review_like_task(task: Task) -> bool:
    return bool(_REVIEW_TASK_RE.search(_task_match_text(task)))


def _is_producer_like_task(task: Task) -> bool:
    text = _task_match_text(task)
    if _REVIEW_TASK_RE.search(text):
        return False
    return bool(_UNIT_TEST_TASK_RE.search(text) or _BUILD_TASK_RE.search(text))


def _is_final_summary_task(task: Task) -> bool:
    return bool(_FINAL_SUMMARY_RE.search(task.title))


def _extract_parallel_perspective_request(content: str) -> tuple[list[str], str | None]:
    match = _PERSPECTIVE_PARALLEL_RE.search(str(content or ""))
    if not match:
        return [], None

    body = match.group("body").strip(" ，,。.;；:：")
    angles = [
        angle.strip(" ，,。.;；:：")
        for angle in re.split(r"[、,，;；]", match.group("angles"))
        if angle and angle.strip(" ，,。.;；:：")
    ]
    if len(angles) < 2 or not body:
        return [], None

    work_steps = [f"{angle}角度{body}" for angle in angles[:5]]
    final = (match.group("final") or "").strip(" ，,。.;；:：") or None
    return work_steps, final


def _replace_task_dependencies(task: Task, depends_on: list[str]) -> Task:
    return Task(
        id=task.id,
        title=task.title,
        assignee=task.assignee,
        depends_on=depends_on,
        done_when=task.done_when,
    )


def _profile_names(profiles: list[dict[str, Any]]) -> set[str]:
    return {str(profile.get("name")) for profile in profiles if str(profile.get("name") or "").strip()}


def _looks_like_implicit_thinking(buffer: str) -> bool:
    """Decide once at the start of a stream whether to treat all unmarked
    text as in-progress reasoning. Returning True hides the body until a
    `</think>` arrives; False keeps the original behaviour (show as content).
    """
    if "</think>" in buffer:
        return True
    stripped = buffer.lstrip().lower()
    return any(stripped.startswith(prefix) for prefix in _IMPLICIT_THINKING_PREFIXES)


def _artifact_items(container: Any) -> list[dict[str, Any]]:
    if not isinstance(container, dict):
        return []
    if container.get("type") == "collection" and isinstance(container.get("items"), list):
        return [item for item in container["items"] if isinstance(item, dict)]
    return [container]


def _artifact_filename_key(filename: Any) -> str:
    return str(filename or "").strip().replace("\\", "/").rsplit("/", 1)[-1].lower()


def _pick_artifact_by_filename(container: Any, filename: Any) -> dict[str, Any] | None:
    key = _artifact_filename_key(filename)
    if not key:
        return None
    for item in _artifact_items(container):
        if _artifact_filename_key(item.get("filename")) == key:
            return item
    return None


def _artifact_body(artifact: dict[str, Any]) -> str:
    for key in ("code", "content"):
        value = artifact.get(key)
        if value is not None and str(value).strip():
            return str(value)
    for key in ("code", "content"):
        if artifact.get(key) is not None:
            return str(artifact.get(key))
    return ""


def _is_valid_artifact_item(artifact: Any) -> bool:
    if not isinstance(artifact, dict):
        return False
    artifact_type = str(artifact.get("type") or "").strip().lower()
    if artifact_type not in {"code", "diff", "html", "file"}:
        return False
    if str(artifact.get("encoding") or "").strip().lower() == "base64":
        return bool(artifact.get("code") or artifact.get("content") or artifact.get("data") or artifact.get("preview"))
    body = _artifact_body(artifact)
    if body.strip():
        return True
    if artifact_type == "file":
        return bool(artifact.get("preview") or artifact.get("mimeType") or artifact.get("mime_type"))
    return False


def _sanitize_artifact(artifact: Any) -> dict[str, Any] | None:
    if not isinstance(artifact, dict):
        return None
    if str(artifact.get("type") or "").strip().lower() == "collection":
        items = [_sanitize_artifact(item) for item in list(artifact.get("items") or [])]
        valid_items = [item for item in items if item is not None]
        if not valid_items:
            return None
        if len(valid_items) == 1:
            return valid_items[0]
        sanitized = dict(artifact)
        sanitized["type"] = "collection"
        sanitized["items"] = valid_items
        sanitized["title"] = sanitized.get("title") or f"{len(valid_items)} artifacts"
        return sanitized
    return artifact if _is_valid_artifact_item(artifact) else None


def _sanitize_deployment(deployment: Any, artifact: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if not isinstance(deployment, dict):
        return None
    sanitized = {
        key: deployment.get(key)
        for key in ("url", "status", "artifactId", "artifactTitle", "inline")
        if deployment.get(key) is not None
    }
    deployment_artifact = _sanitize_artifact(deployment.get("artifact"))
    if artifact is not None:
        sanitized["artifact"] = artifact
    elif deployment_artifact is not None:
        sanitized["artifact"] = deployment_artifact
    return sanitized or None


def _has_artifact_output(parsed: Any) -> bool:
    if parsed is None:
        return False
    if _sanitize_artifact(getattr(parsed, "artifact", None)) is not None:
        return True
    deployment = _sanitize_deployment(getattr(parsed, "deployment", None))
    return deployment is not None and isinstance(deployment.get("artifact"), dict)


def _promises_artifact_output(content: str) -> bool:
    return bool(_ARTIFACT_PROMISE_RE.search(str(content or "").strip()))


def _line_delta_stats(before: str, after: str) -> dict[str, int]:
    before_lines = (before or "").splitlines()
    after_lines = (after or "").splitlines()
    additions = 0
    deletions = 0
    for tag, old_start, old_end, new_start, new_end in difflib.SequenceMatcher(a=before_lines, b=after_lines).get_opcodes():
        if tag == "insert":
            additions += new_end - new_start
        elif tag == "delete":
            deletions += old_end - old_start
        elif tag == "replace":
            deletions += old_end - old_start
            additions += new_end - new_start
    return {"additions": additions, "deletions": deletions}


def _scan_balanced_json_object(text: str, start: int) -> int:
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        ch = text[index]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return index + 1
    return -1


def _can_delta_artifact(artifact: dict[str, Any] | None) -> bool:
    if not isinstance(artifact, dict):
        return False
    if str(artifact.get("encoding") or "").lower() == "base64":
        return False
    return str(artifact.get("type") or "").lower() != "diff"


def _sync_deployment_artifact(deployment: dict[str, Any] | None, artifact: dict[str, Any] | None) -> None:
    if not isinstance(deployment, dict) or not isinstance(artifact, dict):
        return
    current = deployment.get("artifact")
    if not isinstance(current, dict):
        return

    current_id = str(current.get("id") or "").strip()
    current_filename = _artifact_filename_key(current.get("filename"))
    for item in _artifact_items(artifact):
        if current_id and str(item.get("id") or "").strip() == current_id:
            deployment["artifact"] = item
            return
        if current_filename and _artifact_filename_key(item.get("filename")) == current_filename:
            deployment["artifact"] = item
            return


@dataclass(slots=True)
class _ArtifactOperationState:
    has_artifact: bool = False
    operation: str = "none"
    same_artifact_required: bool = False
    requires_read: bool = False
    artifact_id: str = ""
    filename: str = ""
    artifact_type: str = ""
    title: str = ""


@dataclass(slots=True)
class _AgentLoopState:
    prompt_messages: list[dict[str, Any]]
    agent_meta: Any | None
    allowed_tool_names: list[str]
    artifact_state: _ArtifactOperationState
    tool_context: ToolContext
    round_no: int = 0
    protocol_retry_count: int = 0
    final_raw_buffer: str = ""
    artifact_delta_cache: dict[str, dict[str, Any] | None] = field(default_factory=dict)


@dataclass(slots=True)
class _StreamState:
    content: str = ""
    task_status: dict[str, Any] | None = None
    artifact: dict[str, Any] | None = None
    deployment: dict[str, Any] | None = None
    tool_calls: list[ToolInvocation] | None = None
    failed: bool = False
    error: str | None = None


@dataclass(slots=True)
class _ToolRoundResult:
    messages: list[dict[str, Any]]
    failed: bool = False
    error: str | None = None
    stop_after_tools: bool = False


class AgentReplyError(RuntimeError):
    """Raised when a provider returned an error as text rather than exception."""


class AgentDispatcher:
    def __init__(self, manager: BroadcastManager | None = None) -> None:
        self._manager = manager
        self._tool_registry = build_default_registry()

    async def _latest_artifact_by_filename(
        self,
        db_session: AsyncSession,
        session_id: int,
        filename: Any,
        *,
        exclude_message_id: int | None = None,
    ) -> dict[str, Any] | None:
        filename_key = _artifact_filename_key(filename)
        if not filename_key or not hasattr(db_session, "execute"):
            return None

        stmt = (
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .where(ChatMessage.is_user.is_(False))
            .where(ChatMessage.artifact.is_not(None))
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        )
        result = await db_session.execute(stmt)
        for candidate in result.scalars().all():
            if exclude_message_id is not None and getattr(candidate, "id", None) == exclude_message_id:
                continue
            base_artifact = _pick_artifact_by_filename(getattr(candidate, "artifact", None), filename_key)
            if base_artifact is not None and _can_delta_artifact(base_artifact):
                return base_artifact
        return None

    async def _apply_existing_artifact_delta(
        self,
        db_session: AsyncSession,
        session_id: int,
        message_id: int | None,
        artifact: dict[str, Any] | None,
    ) -> None:
        if not isinstance(artifact, dict):
            return

        cache: dict[str, dict[str, Any] | None] = {}
        for item in _artifact_items(artifact):
            if not _can_delta_artifact(item):
                continue
            filename = item.get("filename")
            filename_key = _artifact_filename_key(filename)
            if not filename_key:
                continue
            if filename_key not in cache:
                cache[filename_key] = await self._latest_artifact_by_filename(
                    db_session,
                    session_id,
                    filename_key,
                    exclude_message_id=message_id,
                )
            base_artifact = cache[filename_key]
            if base_artifact is None:
                continue
            base_body = _artifact_body(base_artifact)
            if not base_body.strip():
                continue
            item["changeType"] = "modified"
            item.update(_line_delta_stats(base_body, _artifact_body(item)))

    async def _apply_existing_artifact_delta_to_status(
        self,
        db_session: AsyncSession,
        session_id: int,
        message_id: int | None,
        task_status: dict[str, Any] | None,
        artifact_hint: dict[str, Any] | None,
        cache: dict[str, dict[str, Any] | None],
    ) -> None:
        if not isinstance(task_status, dict) or not isinstance(artifact_hint, dict):
            return
        artifact_type = str(task_status.get("artifactType") or artifact_hint.get("type") or "").lower()
        if artifact_type == "diff":
            task_status["showStats"] = True
            return
        filename = task_status.get("filename") or artifact_hint.get("filename")
        filename_key = _artifact_filename_key(filename)
        if not filename_key:
            return
        if filename_key not in cache:
            cache[filename_key] = await self._latest_artifact_by_filename(
                db_session,
                session_id,
                filename_key,
                exclude_message_id=message_id,
            )
        base_artifact = cache[filename_key]
        if base_artifact is None:
            return

        task_status["action"] = "正在修改"
        task_status["showStats"] = False

    async def handle_message(self, session_id: int, content: str, db_session: AsyncSession) -> None:
        session = await self._get_session(db_session, session_id)
        if session is None:
            raise LookupError(f"Session {session_id} was not found")

        # Content may be empty when the user only attached files/images. In
        # that case the most recent persisted user message still carries the
        # attachments, so dispatch can proceed without text.
        user_content = content.strip()
        if not user_content:
            latest = await self._latest_user_message(db_session, session_id)
            if latest is None or not (latest.attachments or latest.content):
                raise ValueError("content or attachments required")

        await self._touch_session(session, user_content or session.preview or "(attachment)")
        if getattr(session, "status", "active") == "archived":
            session.status = "active"
            session.archived_at = None
        await db_session.flush()

        is_group = self._is_group_session(session, user_content)
        history = await self._load_session_messages(db_session, session_id)

        if is_group:
            await self._run_group_flow(session, history, user_content, db_session)
        else:
            agents = list(session.agents or []) or ["BugWe"]
            history = await self._with_agent_pinned_context(db_session, session, agents[0], history, user_content)
            await self._run_single_flow(session, history, user_content, agents[0], db_session)

        await db_session.commit()

    async def _run_single_flow(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        model_name: str,
        db_session: AsyncSession,
    ) -> None:
        await self._stream_agent_reply(
            session=session,
            model_name=model_name,
            history=history,
            user_content=user_content,
            db_session=db_session,
        )

    async def _run_group_flow(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> None:
        if not _use_pm_scheduler():
            return await self._run_group_flow_legacy(session, history, user_content, db_session)
        return await self._run_group_flow_pm(session, history, user_content, db_session)

    async def _run_group_flow_legacy(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> None:
        prompt_history = self._build_prompt_messages(history, user_content)
        member_names = self._group_member_names(session)
        mentioned_members = self._mentioned_member_names(user_content, ["Orchestrator", *member_names])

        if mentioned_members:
            for member_name in mentioned_members:
                agent_meta = await self._resolve_agent(db_session, member_name)
                if agent_meta is None:
                    continue
                reply = await self._stream_agent_reply(
                    session=session,
                    model_name=member_name,
                    history=prompt_history,
                    user_content=user_content,
                    db_session=db_session,
                    agent_override=(
                        _agent_with_system_prompt(agent_meta, LEGACY_ORCHESTRATOR_SYSTEM_PROMPT)
                        if member_name == "Orchestrator"
                        else None
                    ),
                )
                prompt_history = [
                    *prompt_history,
                    {
                        "role": "assistant",
                        "content": content_with_artifact_context(reply.content, reply.artifact, reply.deployment),
                        "sender": agent_meta.name,
                    },
                ]
            return

        orchestrator_meta = await self._resolve_agent(db_session, "Orchestrator")
        orchestrator = await self._stream_agent_reply(
            session=session,
            model_name="Orchestrator",
            history=prompt_history,
            user_content=user_content,
            db_session=db_session,
            agent_override=_agent_with_system_prompt(orchestrator_meta, LEGACY_ORCHESTRATOR_SYSTEM_PROMPT),
        )
        prompt_history = [
            *prompt_history,
            {
                "role": "assistant",
                "content": content_with_artifact_context(orchestrator.content, orchestrator.artifact, orchestrator.deployment),
                "sender": "Orchestrator",
            },
        ]

        # Chain through the members currently configured on this group.
        member_names = member_names or [agent_meta.name for agent_meta in list_group_agents()]
        for member_name in member_names:
            agent_meta = await self._resolve_agent(db_session, member_name)
            if agent_meta is None:
                continue
            reply = await self._stream_agent_reply(
                session=session,
                model_name=member_name,
                history=prompt_history,
                user_content=user_content,
                db_session=db_session,
            )
            prompt_history = [
                *prompt_history,
                {
                    "role": "assistant",
                    "content": content_with_artifact_context(reply.content, reply.artifact, reply.deployment),
                    "sender": agent_meta.name,
                },
            ]

    async def _run_group_flow_pm(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> None:
        fallback_history = self._build_legacy_fallback_history(history, user_content)
        member_names = self._group_member_names(session)
        mentioned_members = self._mentioned_member_names(user_content, ["Orchestrator", *member_names])
        if mentioned_members:
            return await self._run_group_flow_legacy(session, history, user_content, db_session)

        try:
            available_profiles = await self._available_agent_profiles(db_session, session)
            available_agents = _profile_names(available_profiles)
            if _is_simple_greeting(user_content):
                plan = self._simple_single_plan(user_content, available_agents)
            else:
                orchestrator_meta = await self._resolve_agent(db_session, "Orchestrator")
                graph_override = _agent_with_system_prompt(
                    orchestrator_meta,
                    build_task_graph_system_prompt(),
                )
                graph_reply = await self._collect_agent_reply(
                    model_name="Orchestrator",
                    history=self._build_task_graph_messages(history, user_content),
                    user_content="",
                    db_session=db_session,
                    agent_override=_agent_with_guided_json(graph_override, TaskGraph.model_json_schema()),
                )
                graph = parse_task_graph_json(graph_reply.content)
                validate_task_graph(graph)

                router_override = _agent_with_system_prompt(
                    orchestrator_meta,
                    build_router_system_prompt(available_profiles),
                )
                router = await self._collect_agent_reply(
                    model_name="Orchestrator",
                    history=build_router_messages(_graph_to_payload(graph)),
                    user_content="",
                    db_session=db_session,
                    agent_override=_agent_with_guided_json(router_override, TaskPlan.model_json_schema()),
                )
                plan = parse_plan_json(router.content)
                validate_plan(plan, available_agents)
                if _plan_shape_differs_from_graph(plan, graph):
                    plan = _task_graph_to_unassigned_plan(graph, self._default_assignee(available_agents))
                    plan = self._route_plan_by_tags(plan, available_profiles)
            plan = self._enforce_explicit_parallel_plan(plan, user_content, available_agents)
            plan = self._enforce_explicit_pipeline_plan(plan, user_content, available_agents)
            plan = self._localize_plan_labels(plan, user_content)
            validate_plan(plan, available_agents)
        except (PMValidationError, ValueError) as exc:
            await self.broadcast_synthetic(
                session,
                db_session,
                sender="AgentHub",
                content=f"PM scheduler fallback: {exc}",
                kind="fallback",
            )
            return await self._run_group_flow_legacy(session, fallback_history, user_content, db_session)

        plan_note_content, plan_note_meta = build_plan_analysis_note(plan)
        await self.broadcast_note(
            session,
            db_session,
            plan_note_content,
            subtype=plan_note_meta["subtype"],
            meta=plan_note_meta,
        )

        plan_payload = _plan_to_payload(plan)
        plan_message = await self.broadcast_synthetic(
            session,
            db_session,
            sender="Orchestrator",
            content=json.dumps(plan_payload, ensure_ascii=False),
            kind="task_plan",
        )
        status_lock = asyncio.Lock()

        async def update_current_task_status(task: Task, status: TaskStatus, error: str | None = None) -> None:
            async with status_lock:
                _set_task_plan_status(plan_payload, task.id, status, error)
                plan_message.content = json.dumps(plan_payload, ensure_ascii=False)
                await db_session.flush()
                await db_session.commit()
                await self._broadcast(db_session, session.id, serialize_message(plan_message))

        worker_context = self._pm_recent_context(history, user_content)

        if plan.strategy is Strategy.SINGLE:
            task = plan.tasks[0]
            await self.broadcast_note(
                session,
                db_session,
                f"PM 决定：直接由 {task.assignee} 处理",
                subtype="decision",
                meta={"task_id": task.id, "assignee": task.assignee},
            )
            prompt = build_worker_prompt(task, plan.goal, {}, worker_context)
            await update_current_task_status(task, TaskStatus.RUNNING)
            execution_started_at = time.perf_counter()
            try:
                reply = await self._stream_agent_reply(
                    session=session,
                    model_name=task.assignee,
                    history=prompt,
                    user_content="",
                    db_session=db_session,
                    task_id=task.id,
                    delete_empty_failure=True,
                )
                if self._should_retry_pm_empty_reply(reply):
                    retry_prompt = [
                        *prompt,
                        {
                            "role": "system",
                            "content": EMPTY_REPLY_RETRY_PROMPT,
                            "sender": "AgentHub",
                        },
                    ]
                    reply = await self._stream_agent_reply(
                        session=session,
                        model_name=task.assignee,
                        history=retry_prompt,
                        user_content="",
                        db_session=db_session,
                        task_id=task.id,
                    )
            except Exception as exc:
                message = str(exc)
                await update_current_task_status(task, TaskStatus.FAILED, message)
                await self.broadcast_note(
                    session,
                    db_session,
                    f"Task {task.id} failed: {message}",
                    subtype="failure",
                    meta={
                        "task_id": task.id,
                        "assignee": task.assignee,
                        "status": "failed",
                        "error": message,
                    },
                )
                summary_content, summary_meta = build_final_summary_note(
                    plan,
                    {
                        task.id: TaskResult(
                            task_id=task.id,
                            assignee=task.assignee,
                            status=TaskStatus.FAILED,
                            content="",
                            artifact=None,
                            deployment=None,
                            error=message,
                        )
                    },
                    duration_ms=max(0, round((time.perf_counter() - execution_started_at) * 1000)),
                )
                await self.broadcast_note(
                    session,
                    db_session,
                    summary_content,
                    subtype=summary_meta["subtype"],
                    meta=summary_meta,
            )
                return
            if getattr(reply, "failed", False):
                message = getattr(reply, "error", None) or reply.content or "Agent reply failed"
                await update_current_task_status(task, TaskStatus.FAILED, message)
                await self.broadcast_note(
                    session,
                    db_session,
                    f"Task {task.id} failed: {message}",
                    subtype="failure",
                    meta={
                        "task_id": task.id,
                        "assignee": task.assignee,
                        "status": "failed",
                        "error": message,
                    },
                )
                summary_content, summary_meta = build_final_summary_note(
                    plan,
                    {
                        task.id: TaskResult(
                            task_id=task.id,
                            assignee=task.assignee,
                            status=TaskStatus.FAILED,
                            content=reply.content,
                            artifact=reply.artifact,
                            deployment=reply.deployment,
                            error=message,
                        )
                    },
                    duration_ms=max(0, round((time.perf_counter() - execution_started_at) * 1000)),
                )
                await self.broadcast_note(
                    session,
                    db_session,
                    summary_content,
                    subtype=summary_meta["subtype"],
                    meta=summary_meta,
                )
                return
            if self._pm_reply_is_empty(reply):
                message = EMPTY_REPLY_MESSAGE
                await update_current_task_status(task, TaskStatus.FAILED, message)
                await self.broadcast_note(
                    session,
                    db_session,
                    f"Task {task.id} failed: {message}",
                    subtype="failure",
                    meta={
                        "task_id": task.id,
                        "assignee": task.assignee,
                        "status": "failed",
                        "error": message,
                    },
                )
                summary_content, summary_meta = build_final_summary_note(
                    plan,
                    {
                        task.id: TaskResult(
                            task_id=task.id,
                            assignee=task.assignee,
                            status=TaskStatus.FAILED,
                            content="",
                            artifact=None,
                            deployment=None,
                            error=message,
                        )
                    },
                    duration_ms=max(0, round((time.perf_counter() - execution_started_at) * 1000)),
                )
                await self.broadcast_note(
                    session,
                    db_session,
                    summary_content,
                    subtype=summary_meta["subtype"],
                    meta=summary_meta,
                )
                return
            await update_current_task_status(task, TaskStatus.OK)
            summary_content, summary_meta = build_final_summary_note(
                plan,
                {
                    task.id: TaskResult(
                        task_id=task.id,
                        assignee=task.assignee,
                        status=TaskStatus.OK,
                        content=reply.content,
                        artifact=reply.artifact,
                        deployment=reply.deployment,
                    )
                },
                duration_ms=max(0, round((time.perf_counter() - execution_started_at) * 1000)),
            )
            await self.broadcast_note(
                session,
                db_session,
                summary_content,
                subtype=summary_meta["subtype"],
                meta=summary_meta,
            )
            return

        await db_session.commit()
        scheduler = PMScheduler(
            dispatcher=self,
            session=session,
            session_factory=AsyncSessionLocal,
            available_agents=available_agents,
            history=worker_context,
            status_callback=update_current_task_status,
        )
        await scheduler.run(plan)

    async def _stream_agent_reply(
        self,
        session: ChatSession,
        model_name: str,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
        agent_override: Any | None = None,
        task_id: str | None = None,
        delete_empty_failure: bool = False,
    ) -> _StreamState:
        prompt_messages = self._build_prompt_messages(history, user_content)
        state = _StreamState()
        agent_meta = agent_override or await self._resolve_agent(db_session, model_name)
        allowed_tool_names = self._enabled_tool_names_for_agent(agent_meta)
        artifact_state = self._artifact_operation_state(prompt_messages, user_content)
        if not self._agent_has_guided_json(agent_meta):
            if allowed_tool_names:
                prompt_messages = self._with_tool_prompt(prompt_messages, allowed_tool_names)
            prompt_messages = self._with_artifact_operation_prompt(prompt_messages, artifact_state, allowed_tool_names)
            agent_meta = (
                self._agent_with_tools(agent_meta, allowed_tool_names)
                if allowed_tool_names and self._supports_native_tools(agent_meta)
                else agent_meta
            )

        message = ChatMessage(
            session_id=session.id,
            sender=model_name,
            avatar=_agent_avatar(agent_meta, model_name) if agent_meta else avatar_for_sender(model_name),
            content="",
            task_id=task_id,
            is_user=False,
            task_status=None,
            artifact=None,
            deployment=None,
            reasoning=None,
        )
        db_session.add(message)
        message.streaming = True
        await self._commit_and_broadcast_message(db_session, session.id, message)
        executor = ToolExecutor(self._tool_registry, max_calls_per_message=_TOOL_MAX_CALLS_PER_MESSAGE)
        tool_context = ToolContext(
            session_id=session.id,
            message_id=message.id,
            agent=model_name,
            db_session=db_session,
            task_id=task_id,
            history=history,
            model_capabilities=infer_model_capabilities(agent_meta, agent_name=model_name).to_dict(),
            allowed_tool_names=set(allowed_tool_names),
        )
        loop_state = _AgentLoopState(
            prompt_messages=prompt_messages,
            agent_meta=agent_meta,
            allowed_tool_names=allowed_tool_names,
            artifact_state=artifact_state,
            tool_context=tool_context,
        )
        await self._preflight_artifact_context_for_loop(
            session=session,
            db_session=db_session,
            message=message,
            loop_state=loop_state,
            executor=executor,
        )

        # Accumulate raw text (including any <think>…</think> tags) and split
        # it on every chunk so the broadcast only carries the user-visible part
        # in `content` while reasoning streams into its own field.
        #
        # `implicit_mode` handles the Qwen3 / R1 case where the chat template
        # pre-emits <think> on the server side and the model only outputs the
        # closing tag. Without this, the user would see thinking content
        # briefly flash in the main bubble before snapping into the panel
        # when </think> finally arrives. We decide once on the early prefix.
        while True:
            loop_state.round_no += 1
            raw_buffer = ""
            implicit_mode: bool | None = None
            native_tool_calls: list[ToolInvocation] = []
            stream = (
                call_llm_stream_for_agent(loop_state.prompt_messages, loop_state.agent_meta)
                if loop_state.agent_meta is not None
                else call_llm_stream(loop_state.prompt_messages, model_name)
            )
            last_checkpoint_at = asyncio.get_running_loop().time()
            last_checkpoint_chars = 0
            async for chunk in stream:
                if self._is_tool_call_event(chunk):
                    native_tool_calls.extend(self._tool_invocations_from_event(chunk, model_name, task_id))
                    continue
                if self._is_cli_event(chunk):
                    cli_error = self._cli_event_failure_message(chunk)
                    if cli_error:
                        setattr(message, "_cli_failed", cli_error)
                    await self._append_cli_event_meta(message, chunk)
                    await self._broadcast_cli_event(session.id, message, chunk)
                    await self._broadcast_message(db_session, session.id, message)
                    continue

                raw_buffer += str(chunk)

                if implicit_mode is None and len(raw_buffer) >= 24:
                    implicit_mode = _looks_like_implicit_thinking(raw_buffer)

                if implicit_mode and "</think>" not in raw_buffer and "<think>" not in raw_buffer:
                    # Pure mid-stream reasoning: route everything to the panel.
                    message.content = ""
                    message.reasoning = raw_buffer
                    message.task_status = None
                else:
                    reasoning, visible, _ = extract_thinking(raw_buffer)
                    streamed = stream_agent_output(visible)
                    message.content = streamed.content
                    message.task_status = streamed.task_status
                    await self._apply_existing_artifact_delta_to_status(
                        db_session,
                        session.id,
                        message.id,
                        message.task_status,
                        streamed.artifact_hint,
                        loop_state.artifact_delta_cache,
                    )
                    message.reasoning = reasoning or None

                state.content = raw_buffer  # full raw kept for final parse
                await self._broadcast_message(db_session, session.id, message)

                now = asyncio.get_running_loop().time()
                streamed_chars = len(message.content or "") + len(message.reasoning or "")
                if (
                    now - last_checkpoint_at >= _STREAM_DB_CHECKPOINT_SECONDS
                    or streamed_chars - last_checkpoint_chars >= _STREAM_DB_CHECKPOINT_CHARS
                ):
                    await self._checkpoint_message(db_session, message)
                    last_checkpoint_at = now
                    last_checkpoint_chars = streamed_chars

            loop_state.final_raw_buffer = raw_buffer
            tool_calls = native_tool_calls or self._extract_tool_call_fences(raw_buffer, model_name, task_id)
            if not tool_calls:
                retry_prompt = self._artifact_protocol_retry_prompt(
                    artifact_state=loop_state.artifact_state,
                    raw_buffer=raw_buffer,
                    allowed_tool_names=loop_state.allowed_tool_names,
                )
                if retry_prompt and loop_state.protocol_retry_count < _ARTIFACT_PROTOCOL_MAX_RETRIES:
                    loop_state.protocol_retry_count += 1
                    invalid_visible = self._strip_tool_call_fences(raw_buffer) or "(protocol violation)"
                    raw_buffer = ""
                    loop_state.final_raw_buffer = ""
                    message.content = ""
                    message.reasoning = None
                    message.task_status = {
                        "kind": "agent_progress",
                        "steps": [{"name": "正在按产物协议重新生成", "status": "processing"}],
                    }
                    await self._broadcast_message(db_session, session.id, message)
                    loop_state.prompt_messages = [
                        *loop_state.prompt_messages,
                        {"role": "assistant", "content": _trim_prompt_text(invalid_visible, 1200), "sender": model_name},
                        {"role": "system", "content": retry_prompt, "sender": "AgentHub"},
                    ]
                    continue
                if retry_prompt:
                    setattr(message, "_artifact_protocol_failed", _ARTIFACT_PROTOCOL_FAILED_ERROR)
            if not tool_calls:
                break
            if loop_state.round_no >= _TOOL_MAX_ROUNDS:
                await self._append_tool_meta(message, {"status": "failed", "error": "tool round limit reached"})
                setattr(message, "_tool_failed", "tool round limit reached")
                break
            tool_round = await self._run_tool_round(
                session=session,
                db_session=db_session,
                message=message,
                prompt_messages=loop_state.prompt_messages,
                assistant_raw=raw_buffer,
                tool_calls=tool_calls,
                executor=executor,
                context=loop_state.tool_context,
            )
            loop_state.prompt_messages = tool_round.messages
            if tool_round.failed:
                setattr(message, "_tool_failed", tool_round.error or "tool call failed")
            elif hasattr(message, "_tool_failed"):
                delattr(message, "_tool_failed")
            await self._checkpoint_message(db_session, message)
            if tool_round.stop_after_tools:
                loop_state.final_raw_buffer = self._strip_tool_call_fences(raw_buffer)
                break

        parsed = parse_agent_output(self._strip_tool_call_fences(loop_state.final_raw_buffer))
        reply_error = self._provider_error_from_text(parsed.content)
        tool_error = str(getattr(message, "_tool_failed", "") or "") or None
        cli_error = str(getattr(message, "_cli_failed", "") or "") or None
        protocol_error = str(getattr(message, "_artifact_protocol_failed", "") or "") or None
        tool_artifact, tool_deployment = self._latest_tool_outputs(message)
        final_artifact = None if protocol_error else _sanitize_artifact(tool_artifact or parsed.artifact)
        final_deployment = None if protocol_error else _sanitize_deployment(tool_deployment or parsed.deployment, final_artifact)
        if tool_error and (final_artifact or final_deployment):
            # The agent recovered from a mid-loop tool failure (e.g. a patch
            # conflict followed by a full regeneration) and still delivered an
            # artifact; the failed step stays visible in the tool timeline but
            # must not mark the whole message as failed.
            tool_error = None
        empty_error = None
        if not str(parsed.content or "").strip() and not final_artifact and not final_deployment:
            empty_error = EMPTY_PROVIDER_RESPONSE_ERROR
        final_error = reply_error or tool_error or cli_error or protocol_error or empty_error
        if protocol_error:
            message.content = _ARTIFACT_PROTOCOL_FAILED_MESSAGE
        elif empty_error:
            message.content = _EMPTY_PROVIDER_RESPONSE_MESSAGE
        else:
            message.content = parsed.content
        message.task_status = self._failure_task_status(final_error) if final_error else None
        if final_artifact:
            await self._apply_existing_artifact_delta(db_session, session.id, message.id, final_artifact)
            _sync_deployment_artifact(final_deployment, final_artifact)
        message.artifact = final_artifact
        message.deployment = final_deployment
        message.reasoning = parsed.reasoning or None
        message.streaming = False

        if delete_empty_failure and final_error == EMPTY_PROVIDER_RESPONSE_ERROR:
            state.content = message.content
            state.task_status = message.task_status
            state.artifact = None
            state.deployment = None
            state.failed = True
            state.error = final_error
            await self._delete_message_and_broadcast(db_session, session.id, message)
            return state

        await self._touch_session(session, message.content)
        await self._commit_and_broadcast_message(db_session, session.id, message)

        state.content = message.content
        state.task_status = message.task_status
        state.artifact = message.artifact
        state.deployment = message.deployment
        state.failed = final_error is not None
        state.error = final_error
        return state

    async def _collect_agent_reply(
        self,
        model_name: str,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
        agent_override: Any | None = None,
    ) -> _StreamState:
        prompt_messages = self._build_prompt_messages(history, user_content)
        agent_meta = agent_override or await self._resolve_agent(db_session, model_name)
        stream = (
            call_llm_stream_for_agent(prompt_messages, agent_meta)
            if agent_meta is not None
            else call_llm_stream(prompt_messages, model_name)
        )

        raw_buffer = ""
        async for chunk in stream:
            raw_buffer += chunk

        parsed = parse_agent_output(raw_buffer)
        return _StreamState(
            content=parsed.content,
            task_status=None,
            artifact=parsed.artifact,
            deployment=parsed.deployment,
        )

    def _with_tool_prompt(self, messages: list[dict[str, Any]], tool_names: list[str]) -> list[dict[str, Any]]:
        if any(message.get("sender") == "AgentHub" and "AgentHub tool protocol" in str(message.get("content") or "") for message in messages):
            return messages
        insert_at = 1 if messages and messages[0].get("role") == "system" else 0
        tool_message = {"role": "system", "content": _tool_system_prompt(tool_names), "sender": "AgentHub"}
        return [*messages[:insert_at], tool_message, *messages[insert_at:]]

    def _with_artifact_operation_prompt(
        self,
        messages: list[dict[str, Any]],
        artifact_state: _ArtifactOperationState,
        allowed_tool_names: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if artifact_state.operation != "update" or not artifact_state.same_artifact_required:
            return messages
        if any(
            message.get("sender") == "AgentHub"
            and "Current request is a follow-up edit to an existing AgentHub artifact" in str(message.get("content") or "")
            for message in messages
        ):
            return messages
        state_payload = {
            "has_artifact": artifact_state.has_artifact,
            "operation": artifact_state.operation,
            "same_artifact_required": artifact_state.same_artifact_required,
            "requires_read": artifact_state.requires_read,
            "target": {
                "id": artifact_state.artifact_id,
                "filename": artifact_state.filename,
                "type": artifact_state.artifact_type,
                "title": artifact_state.title,
            },
        }
        prompt = (
            "Current request is a follow-up edit to an existing AgentHub artifact.\n"
            "[AgentHub artifact operation state]\n"
            + json.dumps(state_payload, ensure_ascii=False, indent=2)
            + "\n"
            "You must update the existing artifact, not answer with only a changelog or copy/save/open instructions.\n"
            "If the latest artifact context has `content_truncated` or `read_hint`, output exactly one "
            "`agenthub-tool-call` fenced block for `artifact.read` and stop immediately.\n"
            f"{self._preferred_edit_path_line(allowed_tool_names)}"
            "Keep the existing artifact id and filename from context when modifying the current file. If the request needs an additional page or file (for example a linked secondary page), create it separately under a new filename instead of rewriting everything into one file.\n"
            "Never display `[AgentHub artifact context]` or its JSON to the user."
        )
        insert_at = 1 if messages and messages[0].get("role") == "system" else 0
        if len(messages) > 1 and messages[1].get("role") == "system":
            insert_at = 2
        return [*messages[:insert_at], {"role": "system", "content": prompt, "sender": "AgentHub"}, *messages[insert_at:]]

    def _preferred_edit_path_line(self, allowed_tool_names: list[str] | None) -> str:
        enabled = set(allowed_tool_names or [])
        if "artifact.edit" in enabled:
            return (
                "If full artifact content is available, prefer an `artifact.edit` tool call with exact "
                "old_string/new_string replacements for targeted edits; use a complete updated "
                "`agenthub-artifact` block only for large rewrites.\n"
            )
        if "code.diff_apply_to_artifact" in enabled:
            return (
                "If full artifact content is available, prefer a `code.diff_apply_to_artifact` tool call with a "
                "precise unified diff for small edits; use a complete updated `agenthub-artifact` block for large rewrites.\n"
            )
        return "If full artifact content is available, output a complete updated `agenthub-artifact` block.\n"

    def _artifact_protocol_retry_prompt(
        self,
        *,
        artifact_state: _ArtifactOperationState,
        raw_buffer: str,
        allowed_tool_names: list[str] | None = None,
    ) -> str | None:
        leaked_context = _ARTIFACT_CONTEXT_MARKER in (raw_buffer or "")
        parsed = parse_agent_output(self._strip_tool_call_fences(raw_buffer))
        has_artifact_output = _has_artifact_output(parsed)
        follow_up_missing_artifact = (
            artifact_state.operation == "update"
            and artifact_state.same_artifact_required
            and not has_artifact_output
        )
        artifact_syntax_missing_artifact = "agenthub-artifact" in str(raw_buffer or "").lower() and not has_artifact_output
        promised_missing_artifact = _promises_artifact_output(parsed.content) and not has_artifact_output
        if not leaked_context and not follow_up_missing_artifact and not promised_missing_artifact and not artifact_syntax_missing_artifact:
            return None
        if not leaked_context and has_artifact_output:
            return None
        if leaked_context:
            reason = "You displayed `[AgentHub artifact context]` in the user-facing reply."
        elif artifact_syntax_missing_artifact:
            reason = "You started an AgentHub artifact block but did not emit a valid complete artifact."
        elif promised_missing_artifact:
            reason = "You promised complete code or an updated file but did not emit a valid artifact or tool call."
        else:
            reason = "You answered a follow-up artifact edit without producing an artifact or tool call."
        if artifact_state.requires_read:
            action_line = "- The target artifact requires reading full content. Output exactly one `agenthub-tool-call` fenced block for `artifact.read` and stop.\n"
        elif artifact_state.same_artifact_required:
            enabled = set(allowed_tool_names or [])
            options = []
            if "artifact.edit" in enabled:
                options.append("an `artifact.edit` tool call with exact old_string/new_string replacements (most reliable)")
            if "code.diff_apply_to_artifact" in enabled:
                options.append("a `code.diff_apply_to_artifact` tool call with a precise unified diff")
            options.append("a complete updated `agenthub-artifact` block")
            action_line = f"- Output {', or '.join(options)}.\n"
        else:
            action_line = "- Output a complete `agenthub-artifact` block containing the full deliverable code/file.\n"
        target_line = (
            f"- Target artifact id: `{artifact_state.artifact_id or '(unknown)'}`; filename: `{artifact_state.filename or '(unknown)'}`.\n"
            if artifact_state.same_artifact_required
            else ""
        )
        return (
            "AgentHub protocol violation. "
            f"{reason} Discard that answer and retry now.\n"
            f"{target_line}"
            f"{action_line}"
            "- Skip prose if needed; emit only the tool call or artifact block so the response cannot be truncated before the deliverable.\n"
            "- Keep the existing artifact id and filename when modifying the current file; additional new pages/files may be created under their own filenames.\n"
            "- Do not show `[AgentHub artifact context]`, its JSON, copy/save/open instructions, changelog-only replies, or another 'below is the code' lead-in without the artifact."
        )

    async def _preflight_artifact_context_for_loop(
        self,
        *,
        session: ChatSession,
        db_session: AsyncSession,
        message: ChatMessage,
        loop_state: _AgentLoopState,
        executor: ToolExecutor,
    ) -> None:
        artifact_state = loop_state.artifact_state
        if (
            artifact_state.operation != "update"
            or not artifact_state.same_artifact_required
            or not artifact_state.requires_read
            or "artifact.read" not in loop_state.allowed_tool_names
        ):
            return
        invocation = ToolInvocation(
            id="artifact-preflight-read",
            name="artifact.read",
            arguments={
                "artifact_id": artifact_state.artifact_id,
                "filename": artifact_state.filename,
                "mode": "full",
                "max_chars": 24000,
            },
            agent=message.sender,
            task_id=message.task_id,
        )
        result = await self._execute_preflight_tool(
            session=session,
            db_session=db_session,
            message=message,
            invocation=invocation,
            executor=executor,
            context=loop_state.tool_context,
        )
        if result is None:
            return
        if result.ok:
            artifact_state.requires_read = bool(result.data.get("truncated"))
        tool_result_content = self._preflight_tool_result_content(invocation, result)
        loop_state.prompt_messages = [
            *loop_state.prompt_messages,
            {
                "role": "user",
                "content": f"[AgentHub tool result: {invocation.name}]\n{tool_result_content}",
                "sender": "AgentHub",
            },
            {
                "role": "system",
                "content": (
                    "AgentHub preflight completed. Use the artifact.read result above as the current full target artifact. "
                    "Now produce the requested update for the same artifact id and filename."
                ),
                "sender": "AgentHub",
            },
        ]

    def _preflight_tool_result_content(self, invocation: ToolInvocation, result: ToolResult) -> str:
        payload = {
            "ok": result.ok,
            "tool": invocation.name,
            "content": result.summary(),
            "data": result.data,
        }
        if result.error:
            payload["error"] = result.error
        return json.dumps(payload, ensure_ascii=False)

    async def _execute_preflight_tool(
        self,
        *,
        session: ChatSession,
        db_session: AsyncSession,
        message: ChatMessage,
        invocation: ToolInvocation,
        executor: ToolExecutor,
        context: ToolContext,
    ) -> ToolResult | None:
        record = await self._create_tool_record(db_session, session.id, message.id, invocation)
        await self._broadcast_tool_event(session.id, "tool_call_started", invocation, record, None)
        started = time.perf_counter()
        try:
            result = await executor.execute(context, invocation)
        except Exception as exc:
            duration_ms = max(0, int((time.perf_counter() - started) * 1000))
            await self._finish_tool_record(
                db_session,
                record,
                status="failed",
                summary="",
                error=str(exc),
                artifact=None,
                deployment=None,
                duration_ms=duration_ms,
            )
            await self._append_tool_meta(
                message,
                {
                    "id": invocation.id,
                    "name": invocation.name,
                    "status": "failed",
                    "error": str(exc),
                    "tool_call_db_id": record.id,
                },
            )
            await self._broadcast_tool_event(session.id, "tool_call_failed", invocation, record, {"error": str(exc)})
            await self._broadcast_message(db_session, session.id, message)
            return None

        await self._finish_tool_record(
            db_session,
            record,
            status="completed" if result.ok else "failed",
            summary=result.summary(),
            error=result.error,
            artifact=_sanitize_artifact(result.artifact),
            deployment=_sanitize_deployment(result.deployment, _sanitize_artifact(result.artifact)),
            duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
        )
        result_artifact = _sanitize_artifact(result.artifact)
        result_deployment = _sanitize_deployment(result.deployment, result_artifact)
        await self._append_tool_meta(
            message,
            {
                "id": invocation.id,
                "name": invocation.name,
                "status": "completed" if result.ok else "failed",
                "summary": result.summary(260),
                "duration_ms": result.duration_ms,
                "artifact": self._artifact_meta(result_artifact),
                "deployment": self._deployment_meta(result_deployment),
                "error": result.error,
                "tool_call_db_id": record.id,
            },
        )
        await self._broadcast_tool_event(
            session.id,
            "tool_call_completed" if result.ok else "tool_call_failed",
            invocation,
            record,
            result,
        )
        await self._broadcast_message(db_session, session.id, message)
        return result

    def _artifact_operation_state(self, prompt_messages: list[dict[str, Any]], user_content: str) -> _ArtifactOperationState:
        latest = self._latest_artifact_context_state(prompt_messages)
        if latest is None:
            return _ArtifactOperationState()
        text = str(user_content or "")
        if not _ARTIFACT_EDIT_INTENT_RE.search(text):
            return _ArtifactOperationState(has_artifact=True)
        if _NEW_ARTIFACT_REQUEST_RE.search(text):
            return _ArtifactOperationState(has_artifact=True, operation="create")
        return _ArtifactOperationState(
            has_artifact=True,
            operation="update",
            same_artifact_required=True,
            requires_read=bool(latest.get("content_truncated") or latest.get("read_hint")),
            artifact_id=str(latest.get("id") or ""),
            filename=str(latest.get("filename") or ""),
            artifact_type=str(latest.get("type") or ""),
            title=str(latest.get("title") or ""),
        )

    def _latest_artifact_context_state(self, prompt_messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        for message in reversed(prompt_messages):
            if message.get("role") != "assistant":
                continue
            content = str(message.get("content") or "")
            marker_at = content.find(_ARTIFACT_CONTEXT_MARKER)
            if marker_at < 0:
                continue
            payload = self._load_artifact_context_payload(content[marker_at + len(_ARTIFACT_CONTEXT_MARKER):])
            if not isinstance(payload, dict):
                continue
            artifacts = payload.get("artifacts")
            if isinstance(artifacts, list):
                candidates = [item for item in artifacts if isinstance(item, dict)]
            elif isinstance(artifacts, dict):
                candidates = [artifacts]
            else:
                candidates = [payload] if payload.get("type") else []
            if candidates:
                return candidates[-1]
        return None

    def _load_artifact_context_payload(self, text: str) -> dict[str, Any] | None:
        brace_at = text.find("{")
        if brace_at < 0:
            return None
        end_at = _scan_balanced_json_object(text, brace_at)
        if end_at < 0:
            return None
        try:
            payload = json.loads(text[brace_at:end_at])
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None

    def _agent_with_tools(self, agent: Any, tool_names: list[str]) -> Any:
        tools = self._tool_registry.openai_tools(tool_names)
        if agent is None:
            return None
        if isinstance(agent, dict):
            next_agent = dict(agent)
            next_agent["tool_names"] = list(tool_names)
            next_agent["tools"] = tools
            return next_agent
        return {
            "name": getattr(agent, "name"),
            "avatar": getattr(agent, "avatar", ""),
            "description": getattr(agent, "description", ""),
            "tags": getattr(agent, "tags", None),
            "provider": getattr(agent, "provider", "vllm"),
            "model": getattr(agent, "model", ""),
            "system_prompt": getattr(agent, "system_prompt", ""),
            "enabled": getattr(agent, "enabled", True),
            "group_chain": getattr(agent, "group_chain", False),
            "api_base": getattr(agent, "api_base", ""),
            "api_key": getattr(agent, "api_key", ""),
            "command_path": getattr(agent, "command_path", ""),
            "working_dir": getattr(agent, "working_dir", ""),
            "custom": getattr(agent, "custom", False),
            "tool_names": list(tool_names),
            "tools": tools,
        }

    def _enabled_tool_names_for_agent(self, agent: Any) -> list[str]:
        all_names = self._tool_registry.tool_names()
        known = set(all_names)
        provider = ""
        configured: Any = None
        has_config = False
        if isinstance(agent, dict):
            provider = str(agent.get("provider") or "").strip()
            if "tool_names" in agent:
                configured = agent.get("tool_names")
                has_config = True
            elif "toolNames" in agent:
                configured = agent.get("toolNames")
                has_config = True
        elif agent is not None and hasattr(agent, "tool_names"):
            provider = str(getattr(agent, "provider", "") or "").strip()
            configured = getattr(agent, "tool_names")
            has_config = True
        if not has_config or configured is None:
            provider_defaults = default_agenthub_tools_for_provider(provider)
            if provider_defaults is not None:
                return [name for name in provider_defaults if name in known]
            return all_names
        result: list[str] = []
        for item in list(configured or []):
            name = self._tool_registry.resolve_name(str(item or "").strip())
            if name in known and name not in result:
                result.append(name)
        if set(result) >= LEGACY_V1_FULL_TOOLSET:
            # A stored list covering every tool that existed when it was saved
            # means the user selected "all tools"; honour that intent for tools
            # registered after the snapshot instead of silently excluding them.
            return all_names
        return result

    def _supports_native_tools(self, agent: Any) -> bool:
        if agent is None:
            return False
        provider = str(agent.get("provider") if isinstance(agent, dict) else getattr(agent, "provider", "")).strip()
        if provider == "openai":
            return True
        if provider in {"openai_compatible", "vllm", "qwen"}:
            return _OPENAI_COMPAT_NATIVE_TOOLS
        return False

    def _agent_has_guided_json(self, agent: Any) -> bool:
        if agent is None:
            return False
        if isinstance(agent, dict):
            return isinstance(agent.get("guided_json") or agent.get("guidedJson"), dict)
        return isinstance(getattr(agent, "guided_json", None) or getattr(agent, "guidedJson", None), dict)

    def _provider_error_from_text(self, content: str) -> str | None:
        text = str(content or "").strip()
        if not text:
            return None
        head = text[:1600]
        if any(marker in head for marker in _PROVIDER_ERROR_MARKERS):
            return _trim_prompt_text(text, 900)
        return None

    def _pm_reply_is_empty(self, reply: Any) -> bool:
        return (
            not str(getattr(reply, "content", "") or "").strip()
            and not getattr(reply, "artifact", None)
            and not getattr(reply, "deployment", None)
        )

    def _should_retry_pm_empty_reply(self, reply: Any) -> bool:
        error = str(getattr(reply, "error", "") or "")
        return self._pm_reply_is_empty(reply) or error == EMPTY_PROVIDER_RESPONSE_ERROR

    def _failure_task_status(self, error: str) -> dict[str, Any]:
        return {
            "kind": "agent_error",
            "steps": [
                {
                    "name": _trim_prompt_text(error, 240),
                    "status": "failed",
                }
            ],
        }

    def _is_tool_call_event(self, chunk: Any) -> bool:
        return isinstance(chunk, dict) and chunk.get("type") == "tool_calls" and isinstance(chunk.get("calls"), list)

    def _is_cli_event(self, chunk: Any) -> bool:
        return isinstance(chunk, CliEventDelta) or (
            isinstance(chunk, dict) and chunk.get("type") == "cli_event"
        )

    def _cli_event_payload(self, event: CliEventDelta | dict[str, Any]) -> dict[str, Any]:
        if isinstance(event, CliEventDelta):
            return event.to_dict()
        payload = dict(event.get("event") or event)
        payload.pop("type", None)
        return {key: value for key, value in payload.items() if value not in (None, "")}

    def _cli_event_failure_message(self, event: CliEventDelta | dict[str, Any]) -> str | None:
        payload = self._cli_event_payload(event)
        status = str(payload.get("status") or "").lower()
        kind = str(payload.get("kind") or "").lower()
        if status != "failed" and kind not in {"error", "stderr"}:
            return None
        parts = [
            str(payload.get("title") or "").strip(),
            str(payload.get("detail") or payload.get("output") or "").strip(),
        ]
        message = " ".join(part for part in parts if part).strip() or "CLI execution failed"
        return _trim_prompt_text(message, 900)

    def _tool_invocations_from_event(self, event: dict[str, Any], agent: str, task_id: str | None) -> list[ToolInvocation]:
        invocations: list[ToolInvocation] = []
        for index, item in enumerate(event.get("calls") or []):
            if isinstance(item, ToolCallDelta):
                invocations.append(
                    ToolInvocation(
                        id=item.id or f"tool-call-{index}",
                        name=item.name,
                        arguments=dict(item.arguments or {}),
                        agent=agent,
                        task_id=task_id,
                    )
                )
            elif isinstance(item, dict):
                invocations.append(
                    ToolInvocation(
                        id=str(item.get("id") or f"tool-call-{index}"),
                        name=str(item.get("name") or item.get("tool") or ""),
                        arguments=dict(item.get("arguments") or {}),
                        agent=agent,
                        task_id=task_id,
                    )
                )
        return [item for item in invocations if item.name]

    async def _append_cli_event_meta(self, message: ChatMessage, event: CliEventDelta | dict[str, Any]) -> None:
        item = self._cli_event_payload(event)
        if not item:
            return
        meta = dict(message.meta or {})
        meta["kind"] = meta.get("kind") or "agent_message"
        events = list(meta.get("cli_events") or [])
        item_id = item.get("id")
        replaced = False
        for index, existing in enumerate(events):
            if item_id and existing.get("id") == item_id:
                merged = dict(existing)
                merged.update(item)
                events[index] = merged
                replaced = True
                break
        if not replaced:
            events.append(item)
        meta["cli_events"] = events[-80:]
        message.meta = meta

    async def _broadcast_cli_event(
        self,
        session_id: int,
        message: ChatMessage,
        event: CliEventDelta | dict[str, Any],
    ) -> None:
        payload = self._cli_event_payload(event)
        if not payload:
            return
        await self._broadcast(
            None,
            session_id,
            {
                "type": "cli_event",
                "session_id": session_id,
                "message_id": message.id,
                "cli_event": payload,
            },
        )  # type: ignore[arg-type]

    def _extract_tool_call_fences(self, content: str, agent: str, task_id: str | None) -> list[ToolInvocation]:
        invocations: list[ToolInvocation] = []
        matches = [
            *_TOOL_FENCE_RE.finditer(content or ""),
            *_TOOL_BRACKET_RE.finditer(content or ""),
        ]
        matches.sort(key=lambda item: item.start())
        for index, match in enumerate(matches):
            try:
                payload = json.loads(match.group("body").strip())
            except json.JSONDecodeError:
                continue
            candidates = payload if isinstance(payload, list) else payload.get("tools") if isinstance(payload, dict) and isinstance(payload.get("tools"), list) else [payload]
            for item in candidates:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("tool") or item.get("name") or "").strip()
                if not name:
                    continue
                invocations.append(
                    ToolInvocation(
                        id=str(item.get("id") or f"fence-tool-{index}-{len(invocations)}"),
                        name=name,
                        arguments=dict(item.get("arguments") or item.get("args") or {}),
                        agent=agent,
                        task_id=task_id,
                    )
                )
        return invocations

    def _strip_tool_call_fences(self, content: str) -> str:
        text = _TOOL_FENCE_RE.sub("", content or "")
        text = _TOOL_BRACKET_RE.sub("", text)
        return text.strip()

    async def _run_tool_round(
        self,
        *,
        session: ChatSession,
        db_session: AsyncSession,
        message: ChatMessage,
        prompt_messages: list[dict[str, Any]],
        assistant_raw: str,
        tool_calls: list[ToolInvocation],
        executor: ToolExecutor,
        context: ToolContext,
    ) -> _ToolRoundResult:
        result_messages: list[dict[str, Any]] = []
        failed = False
        first_error: str | None = None
        produced_artifact = False
        produced_deployment = False
        for invocation in tool_calls:
            resolved_name = self._tool_registry.resolve_name(invocation.name)
            if resolved_name != invocation.name:
                invocation = ToolInvocation(
                    id=invocation.id,
                    name=resolved_name,
                    arguments=invocation.arguments,
                    agent=invocation.agent,
                    task_id=invocation.task_id,
                )
            record = await self._create_tool_record(db_session, session.id, message.id, invocation)
            await self._append_tool_meta(
                message,
                {
                    "id": invocation.id,
                    "name": invocation.name,
                    "status": "running",
                    "arguments": invocation.arguments,
                    "task_id": invocation.task_id,
                },
            )
            await self._broadcast_tool_event(session.id, "tool_call_started", invocation, record, None)
            try:
                result = await executor.execute(context, invocation)
            except ToolError as exc:
                result = None
                failed = True
                first_error = first_error or str(exc)
                await self._finish_tool_record(db_session, record, status="failed", summary="", error=str(exc), artifact=None, deployment=None, duration_ms=None)
                await self._append_tool_meta(
                    message,
                    {
                        "id": invocation.id,
                        "name": invocation.name,
                        "status": "failed",
                        "error": str(exc),
                        "tool_call_db_id": record.id,
                    },
                )
                await self._broadcast_tool_event(session.id, "tool_call_failed", invocation, record, {"error": str(exc)})
                result_messages.append(
                    {
                        "role": "user",
                        "content": f"[AgentHub tool result: {invocation.name}]\n"
                        + json.dumps({"ok": False, "error": str(exc), "tool": invocation.name}, ensure_ascii=False),
                        "sender": "AgentHub",
                    }
                )
                continue

            await self._finish_tool_record(
                db_session,
                record,
                status="completed" if result.ok else "failed",
                summary=result.summary(),
                error=result.error,
                artifact=_sanitize_artifact(result.artifact),
                deployment=_sanitize_deployment(result.deployment, _sanitize_artifact(result.artifact)),
                duration_ms=result.duration_ms,
            )
            if not result.ok:
                failed = True
                first_error = first_error or result.error or result.summary() or f"tool failed: {invocation.name}"
            result_artifact = _sanitize_artifact(result.artifact)
            result_deployment = _sanitize_deployment(result.deployment, result_artifact)
            if result_artifact:
                setattr(message, "_latest_tool_artifact", result_artifact)
                produced_artifact = True
            if result_deployment:
                setattr(message, "_latest_tool_deployment", result_deployment)
                produced_deployment = True
            await self._append_tool_meta(
                message,
                {
                    "id": invocation.id,
                    "name": invocation.name,
                    "status": "completed" if result.ok else "failed",
                    "summary": result.summary(260),
                    "duration_ms": result.duration_ms,
                    "artifact": self._artifact_meta(result_artifact),
                    "deployment": self._deployment_meta(result_deployment),
                    "error": result.error,
                    "tool_call_db_id": record.id,
                },
            )
            await self._broadcast_tool_event(session.id, "tool_call_completed" if result.ok else "tool_call_failed", invocation, record, result)
            result_messages.append(
                {
                    "role": "user",
                    "content": f"[AgentHub tool result: {invocation.name}]\n" + result.to_model_message(invocation)["content"],
                    "sender": "AgentHub",
                }
            )

        assistant_visible = self._strip_tool_call_fences(assistant_raw)
        next_messages = list(prompt_messages)
        next_messages.append({"role": "assistant", "content": assistant_visible or "(tool call requested)", "sender": message.sender})
        next_messages.extend(result_messages)
        return _ToolRoundResult(
            messages=next_messages,
            failed=failed,
            error=first_error,
            stop_after_tools=not failed and (produced_artifact or produced_deployment),
        )

    async def _create_tool_record(
        self,
        db_session: AsyncSession,
        session_id: int,
        message_id: int | None,
        invocation: ToolInvocation,
    ) -> ToolCall:
        record = ToolCall(
            session_id=session_id,
            message_id=message_id,
            task_id=invocation.task_id,
            agent=invocation.agent,
            tool_call_id=invocation.id,
            tool_name=invocation.name,
            arguments=invocation.arguments,
            status="running",
            result_summary="",
            created_at=datetime.utcnow(),
        )
        db_session.add(record)
        await db_session.flush()
        return record

    async def _finish_tool_record(
        self,
        db_session: AsyncSession,
        record: ToolCall,
        *,
        status: str,
        summary: str,
        error: str | None,
        artifact: dict[str, Any] | None,
        deployment: dict[str, Any] | None,
        duration_ms: int | None,
    ) -> None:
        record.status = status
        record.result_summary = summary[:2000]
        record.error = error
        record.artifact = artifact
        record.deployment = deployment
        record.duration_ms = duration_ms
        record.completed_at = datetime.utcnow()
        await db_session.flush()

    async def _append_tool_meta(self, message: ChatMessage, item: dict[str, Any]) -> None:
        meta = dict(message.meta or {})
        meta["kind"] = meta.get("kind") or "agent_message"
        tool_calls = list(meta.get("tool_calls") or [])
        item_id = item.get("id")
        replaced = False
        for index, existing in enumerate(tool_calls):
            if item_id and existing.get("id") == item_id:
                merged = dict(existing)
                merged.update({key: value for key, value in item.items() if value is not None})
                tool_calls[index] = merged
                replaced = True
                break
        if not replaced:
            tool_calls.append({key: value for key, value in item.items() if value is not None})
        meta["tool_calls"] = tool_calls
        message.meta = meta

    async def _broadcast_tool_event(
        self,
        session_id: int,
        event_type: str,
        invocation: ToolInvocation,
        record: ToolCall,
        result: ToolResult | dict[str, Any] | None,
    ) -> None:
        payload: dict[str, Any] = {
            "type": event_type,
            "session_id": session_id,
            "tool_call": {
                "id": invocation.id,
                "db_id": record.id,
                "message_id": record.message_id,
                "name": invocation.name,
                "agent": invocation.agent,
                "task_id": invocation.task_id,
                "status": record.status,
                "arguments": invocation.arguments,
                "started_at": record.created_at.isoformat() if record.created_at else None,
            },
        }
        if isinstance(result, ToolResult):
            result_artifact = _sanitize_artifact(result.artifact)
            result_deployment = _sanitize_deployment(result.deployment, result_artifact)
            payload["tool_call"].update(
                {
                    "summary": result.summary(260),
                    "duration_ms": result.duration_ms,
                    "artifact": self._artifact_meta(result_artifact),
                    "deployment": self._deployment_meta(result_deployment),
                    "error": result.error,
                }
            )
        elif isinstance(result, dict):
            payload["tool_call"].update(result)
        await self._broadcast(None, session_id, payload)  # type: ignore[arg-type]

    def _latest_tool_outputs(self, message: ChatMessage) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        return getattr(message, "_latest_tool_artifact", None), getattr(message, "_latest_tool_deployment", None)

    def _artifact_meta(self, artifact: dict[str, Any] | None) -> dict[str, Any] | None:
        artifact = _sanitize_artifact(artifact)
        if not artifact:
            return None
        meta = {
            key: artifact.get(key)
            for key in (
                "id",
                "type",
                "title",
                "filename",
                "language",
                "mimeType",
                "encoding",
                "additions",
                "deletions",
                "changeType",
                "change_type",
                "code",
                "content",
            )
            if artifact.get(key) is not None
        }
        if isinstance(artifact.get("stats"), dict):
            meta["stats"] = artifact["stats"]
        preview = artifact.get("preview")
        if isinstance(preview, dict):
            meta["preview"] = {
                key: preview.get(key)
                for key in ("status", "kind", "renderer", "pageCount", "reason")
                if preview.get(key) is not None
            }
        return meta

    def _deployment_meta(self, deployment: dict[str, Any] | None) -> dict[str, Any] | None:
        deployment = _sanitize_deployment(deployment)
        if not deployment:
            return None
        meta = {
            key: deployment.get(key)
            for key in ("url", "status", "artifactId", "artifactTitle", "inline")
            if deployment.get(key) is not None
        }
        return meta

    async def _broadcast(self, db_session: AsyncSession, session_id: int, payload: dict[str, Any]) -> None:
        if self._manager is None:
            return
        await self._manager.broadcast_session(session_id, payload)

    async def _checkpoint_message(self, db_session: AsyncSession, message: ChatMessage) -> None:
        await db_session.flush()
        if hasattr(db_session, "commit"):
            await db_session.commit()

    async def _broadcast_message(
        self,
        db_session: AsyncSession,
        session_id: int,
        message: ChatMessage,
    ) -> None:
        await self._broadcast(db_session, session_id, serialize_message(message))

    async def _commit_and_broadcast_message(
        self,
        db_session: AsyncSession,
        session_id: int,
        message: ChatMessage,
    ) -> None:
        await db_session.flush()
        payload = serialize_message(message)
        if hasattr(db_session, "commit"):
            await db_session.commit()
        await self._broadcast(db_session, session_id, payload)

    async def _delete_message_and_broadcast(
        self,
        db_session: AsyncSession,
        session_id: int,
        message: ChatMessage,
    ) -> None:
        message_id = message.id
        await db_session.delete(message)
        if hasattr(db_session, "commit"):
            await db_session.commit()
        else:
            await db_session.flush()
        await self._broadcast(
            db_session,
            session_id,
            {"type": "message_deleted", "session_id": session_id, "id": message_id},
        )

    async def broadcast_synthetic(
        self,
        session: ChatSession,
        db_session: AsyncSession,
        *,
        sender: str,
        content: str,
        kind: str,
        avatar: str | None = None,
        meta: dict | None = None,
    ) -> ChatMessage:
        message = ChatMessage(
            session_id=session.id,
            sender=sender,
            avatar=avatar or avatar_for_sender(sender),
            content=content,
            kind=kind,
            is_user=False,
            task_status=None,
            artifact=None,
            deployment=None,
            reasoning=None,
            meta=meta,
        )
        db_session.add(message)
        await self._touch_session(session, content)
        await db_session.flush()
        await self._broadcast(db_session, session.id, serialize_message(message))
        return message

    async def broadcast_note(
        self,
        session: ChatSession,
        db_session: AsyncSession,
        content: str,
        *,
        subtype: str | None = None,
        meta: dict | None = None,
    ) -> ChatMessage:
        # The frontend uses `meta.subtype` to choose between the PM plan
        # card, summary card, and inline notice strip. Callers can keep the
        # 1-arg form and get a plain-text bubble (legacy path) — only the
        # PM scheduler upgrades to structured notes.
        combined_meta: dict | None
        if subtype is None and meta is None:
            combined_meta = None
        else:
            combined_meta = {"kind": "pm_note"}
            if subtype is not None:
                combined_meta["subtype"] = subtype
            if meta:
                combined_meta.update(meta)
        return await self.broadcast_synthetic(
            session,
            db_session,
            sender="AgentHub",
            content=content,
            kind="note",
            avatar=avatar_for_sender("AgentHub"),
            meta=combined_meta,
        )

    async def _get_session(self, db_session: AsyncSession, session_id: int) -> ChatSession | None:
        return await db_session.get(ChatSession, session_id)

    async def _load_agent_overrides(self, db_session: AsyncSession) -> dict[str, dict[str, Any]]:
        setting = await db_session.get(AppSetting, AGENT_OVERRIDES_KEY)
        value = dict(getattr(setting, "value", None) or {})
        return {str(key): dict(item or {}) for key, item in value.items()}

    async def _resolve_agent(self, db_session: AsyncSession, name: str):
        builtin = get_agent(name)
        if builtin is not None:
            override = (await self._load_agent_overrides(db_session)).get(name)
            if override and override.get("hidden"):
                return None
            return _apply_agent_override(builtin, override)

        stmt = select(CustomAgent).where(CustomAgent.name == name, CustomAgent.enabled.is_(True))
        result = await db_session.execute(stmt)
        custom = result.scalar_one_or_none()
        return agent_meta_from_custom(custom) if custom is not None else None

    async def _latest_user_message(self, db_session: AsyncSession, session_id: int) -> ChatMessage | None:
        stmt = (
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id, ChatMessage.is_user.is_(True))
            .order_by(ChatMessage.id.desc())
            .limit(1)
        )
        result = await db_session.execute(stmt)
        return result.scalar_one_or_none()

    async def _with_agent_pinned_context(
        self,
        db_session: AsyncSession,
        session: ChatSession,
        agent_name: str,
        history: list[dict[str, Any]],
        user_content: str,
    ) -> list[dict[str, Any]]:
        """Pins act as the agent's memory, not the task's: for single-agent
        chats the pinned-context block also carries pins from this agent's
        other single sessions, so a fact pinned in one task is remembered in
        the next. Group-session pins stay local to their conversation."""
        shared = await self._load_agent_pinned_history(db_session, agent_name, exclude_session_id=session.id)
        if not shared:
            return history
        # Shared pins go first so the newest-first compaction keeps the
        # current session's own pins when the context budget runs out.
        block = _pinned_context_prompt_message([*shared, *history], user_content)
        if block is None:
            return history
        return [block, *history]

    async def _load_agent_pinned_history(
        self,
        db_session: AsyncSession,
        agent_name: str,
        *,
        exclude_session_id: int,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(ChatMessage, ChatSession)
            .join(ChatSession, ChatMessage.session_id == ChatSession.id)
            .where(
                ChatMessage.pinned.is_(True),
                ChatMessage.session_id != exclude_session_id,
                ChatSession.type == "single",
            )
            .order_by(ChatMessage.pinned_at.desc(), ChatMessage.id.desc())
        )
        result = await db_session.execute(stmt)
        shared: list[dict[str, Any]] = []
        for message, chat_session in result.all():
            if agent_name not in (chat_session.agents or []):
                continue
            shared.append(
                {
                    "id": message.id,
                    "role": "user" if message.is_user else "assistant",
                    # Plain content only — foreign artifacts would bloat the
                    # pinned block and leak another task's deliverables.
                    "content": str(message.content or ""),
                    "sender": message.sender,
                    "kind": message.kind or "message",
                    "pinned": True,
                    "pinned_at": message.pinned_at,
                    "attachments": [],
                }
            )
            if len(shared) >= _PINNED_CONTEXT_MESSAGE_LIMIT:
                break
        return list(reversed(shared))

    async def _load_session_messages(self, db_session: AsyncSession, session_id: int) -> list[dict[str, Any]]:
        stmt = select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        result = await db_session.execute(stmt)
        return [
            {
                "id": message.id,
                "role": "user" if message.is_user else "assistant",
                "content": content_with_artifact_context(message.content, message.artifact, message.deployment),
                "sender": message.sender,
                "kind": message.kind or "message",
                "pinned": bool(message.pinned),
                "pinned_at": message.pinned_at,
                # Image/file descriptors flow through history so vision-capable
                # adapters can turn them into multimodal content blocks.
                "attachments": message.attachments or [],
            }
            for message in result.scalars().all()
        ]

    async def _available_agent_names(self, db_session: AsyncSession, session: ChatSession) -> set[str]:
        names: set[str] = set()
        for name in self._group_member_names(session):
            agent_meta = await self._resolve_agent(db_session, name)
            if agent_meta is not None and bool(getattr(agent_meta, "enabled", True)):
                names.add(name)
        return names

    async def _available_agent_profiles(self, db_session: AsyncSession, session: ChatSession) -> list[dict[str, Any]]:
        profiles: list[dict[str, Any]] = []
        seen: set[str] = set()
        for name in self._group_member_names(session):
            if name in seen:
                continue
            seen.add(name)
            agent_meta = await self._resolve_agent(db_session, name)
            if agent_meta is None or not bool(getattr(agent_meta, "enabled", True)):
                continue
            profiles.append(
                {
                    "name": str(getattr(agent_meta, "name", name)),
                    "tags": _clean_agent_tags(list(getattr(agent_meta, "tags", []) or [])),
                    "description": str(getattr(agent_meta, "description", "") or ""),
                }
            )
        return profiles

    def _pm_recent_context(self, history: list[dict[str, Any]], user_content: str) -> list[dict[str, Any]]:
        return _combine_pinned_and_recent_context(
            history,
            user_content,
            recent_limit=_PM_CONTEXT_MESSAGE_LIMIT,
            recent_char_limit=_PM_CONTEXT_CHAR_LIMIT,
            recent_total_char_limit=_PM_CONTEXT_TOTAL_CHAR_LIMIT,
        )

    def _build_task_graph_messages(self, history: list[dict[str, Any]], user_content: str) -> list[dict[str, Any]]:
        return build_task_graph_messages(
            self._pm_recent_context(history, user_content),
            _trim_prompt_text(user_content, 1000),
        )

    def _build_legacy_fallback_history(self, history: list[dict[str, Any]], user_content: str) -> list[dict[str, Any]]:
        return _combine_pinned_and_recent_context(
            history,
            user_content,
            recent_limit=_LEGACY_FALLBACK_MESSAGE_LIMIT,
            recent_char_limit=_LEGACY_FALLBACK_CHAR_LIMIT,
            recent_total_char_limit=_LEGACY_FALLBACK_TOTAL_CHAR_LIMIT,
        )

    def _simple_single_plan(self, user_content: str, available_agents: set[str]) -> TaskPlan:
        assignee = self._default_assignee(available_agents)
        chinese = _prefers_chinese(user_content)
        return TaskPlan(
            version=1,
            strategy=Strategy.SINGLE,
            goal=_trim_prompt_text(user_content, 200) or ("回复用户。" if chinese else "Respond to the user."),
            tasks=[
                Task(
                    id="t1",
                    title="回应用户问候" if chinese else "Respond conversationally to the user's greeting",
                    assignee=assignee,
                    depends_on=[],
                    done_when="用户收到简洁友好的回复。" if chinese else "The user receives a concise, friendly reply.",
                )
            ],
        )

    def _default_assignee(self, available_agents: set[str]) -> str:
        return "Qwen" if "Qwen" in available_agents else next((name for name in sorted(available_agents) if name != "Orchestrator"), "Orchestrator")

    def _route_plan_by_tags(self, plan: TaskPlan, available_profiles: list[dict[str, Any]]) -> TaskPlan:
        if not available_profiles:
            return plan

        profile_by_name = {_profile_name(profile): profile for profile in available_profiles if _profile_name(profile)}
        member_names = list(profile_by_name)
        assignee_by_task_id: dict[str, str] = {}
        tasks: list[Task] = []

        for task in plan.tasks:
            avoid: str | None = None
            if _is_review_like_task(task):
                for dep_id in task.depends_on:
                    if dep_id in assignee_by_task_id:
                        avoid = assignee_by_task_id[dep_id]
                        break

            scored = [
                (name, _profile_score_for_task(profile_by_name[name], task))
                for name in member_names
            ]
            best_overall_name, best_overall_score = max(
                scored,
                key=lambda item: (item[1], -member_names.index(item[0])),
            )
            non_avoided = [item for item in scored if item[0] != avoid] or scored
            best_non_avoided_name, best_non_avoided_score = max(
                non_avoided,
                key=lambda item: (item[1], -member_names.index(item[0])),
            )
            if avoid and best_overall_name == avoid and best_overall_score > best_non_avoided_score:
                best_name = best_overall_name
            else:
                best_name = best_non_avoided_name
            assignee_by_task_id[task.id] = best_name
            tasks.append(
                Task(
                    id=task.id,
                    title=task.title,
                    assignee=best_name,
                    depends_on=list(task.depends_on),
                    done_when=task.done_when,
                )
            )

        return TaskPlan(version=plan.version, strategy=plan.strategy, goal=plan.goal, tasks=tasks)

    def _localize_plan_labels(self, plan: TaskPlan, user_content: str) -> TaskPlan:
        if not _prefers_chinese(user_content):
            return plan

        tasks: list[Task] = []
        for task in plan.tasks:
            title = task.title if _prefers_chinese(task.title) else f"处理任务：{task.title}"
            done_when = (
                task.done_when
                if _prefers_chinese(task.done_when)
                else f"完成并给出中文结果：{title}"
            )
            tasks.append(
                Task(
                    id=task.id,
                    title=title,
                    assignee=task.assignee,
                    depends_on=list(task.depends_on),
                    done_when=done_when,
                )
            )

        goal = plan.goal if _prefers_chinese(plan.goal) else _trim_prompt_text(user_content, 200)
        return TaskPlan(
            version=plan.version,
            strategy=plan.strategy,
            goal=goal or "完成用户请求",
            tasks=tasks,
        )

    def _enforce_explicit_parallel_plan(self, plan: TaskPlan, user_content: str, available_agents: set[str]) -> TaskPlan:
        content = str(user_content or "")
        if plan.strategy is not Strategy.SINGLE or len(plan.tasks) != 1:
            return plan
        if not _PARALLEL_INTENT_RE.search(content):
            return plan

        work_steps, final_step = _extract_parallel_perspective_request(content)
        if not work_steps:
            raw_steps = [
                step.strip(" ，,。.;；:：")
                for step in re.split(r"[、,，;；]", content)
                if step and step.strip(" ，,。.;；:：")
            ]
            work_steps = [
                step
                for step in raw_steps
                if not _PARALLEL_INTENT_RE.fullmatch(step)
                and not _FINAL_SUMMARY_RE.search(step)
                and (
                    _UNIT_TEST_TASK_RE.search(step)
                    or _REVIEW_TASK_RE.search(step)
                    or _ARCH_TASK_RE.search(step)
                    or _BUILD_TASK_RE.search(step)
                    or _ANALYZE_TASK_RE.search(step)
                )
            ]
            final_step = None
        if len(work_steps) < 2:
            return plan

        member_names = _member_names(available_agents)
        if not member_names:
            return plan

        chinese = _prefers_chinese(content)
        tasks: list[Task] = []
        used_assignees: set[str] = set()
        for index, step in enumerate(work_steps[:5], start=1):
            assignee = _pick_member_for_text(step, member_names, plan.tasks[0].assignee, avoid=None)
            if assignee in used_assignees and len(member_names) > len(used_assignees):
                assignee = _pick_member_for_text(step, member_names, plan.tasks[0].assignee, avoid=assignee)
            used_assignees.add(assignee)
            title = _trim_prompt_text(step, 120)
            tasks.append(
                Task(
                    id=f"t{index}",
                    title=title,
                    assignee=assignee,
                    depends_on=[],
                    done_when=f"完成本项并给出可汇总的结果：{title}" if chinese else f"Complete this work item with a result that can be summarized: {title}",
                )
            )

        if (final_step or _FINAL_SUMMARY_RE.search(content)) and len(tasks) < 6:
            summary_title = _trim_prompt_text(final_step or ("汇总优先级建议" if _prefers_chinese(content) else "Synthesize final recommendation"), 120)
            summary_assignee = _pick_member_for_text(summary_title, member_names, plan.tasks[0].assignee)
            tasks.append(
                Task(
                    id=f"t{len(tasks) + 1}",
                    title=summary_title if chinese else "Synthesize final report",
                    assignee=summary_assignee,
                    depends_on=[task.id for task in tasks],
                    done_when=f"整合各项结果，形成{summary_title}。" if chinese else "A structured final report integrates the work item results.",
                )
            )

        return TaskPlan(
            version=1,
            strategy=Strategy.PLAN,
            goal=plan.goal,
            tasks=self._enforce_review_dependencies(tasks),
        )

    def _enforce_review_dependencies(self, tasks: list[Task]) -> list[Task]:
        adjusted: list[Task] = []
        latest_producer_id: str | None = None
        reviewed_producer_ids: set[str] = set()

        for task in tasks:
            if _is_final_summary_task(task):
                adjusted.append(task)
                continue

            if _is_review_like_task(task) and latest_producer_id and latest_producer_id not in task.depends_on:
                depends_on = [*task.depends_on, latest_producer_id]
                adjusted.append(_replace_task_dependencies(task, depends_on))
                reviewed_producer_ids.add(latest_producer_id)
                continue

            adjusted.append(task)
            if _is_producer_like_task(task) and task.id not in reviewed_producer_ids:
                latest_producer_id = task.id

        return adjusted

    def _enforce_explicit_pipeline_plan(self, plan: TaskPlan, user_content: str, available_agents: set[str]) -> TaskPlan:
        if plan.strategy is not Strategy.SINGLE or len(plan.tasks) != 1:
            return plan

        steps = [
            step
            for step in _STEP_SPLIT_RE.split(str(user_content or ""))
            if step and step.strip()
        ]
        needs_review = any(_REVIEW_TASK_RE.search(step) for step in steps) or bool(_REVIEW_TASK_RE.search(str(user_content or "")))
        has_build = any(_BUILD_TASK_RE.search(step) for step in steps) or bool(_BUILD_TASK_RE.search(str(user_content or "")))
        if len(steps) < 2 or not (needs_review or len(steps) >= 3):
            return plan

        member_names = [name for name in sorted(available_agents) if name != "Orchestrator"]
        if not member_names:
            return plan

        chinese = _prefers_chinese(user_content)
        creator = plan.tasks[0].assignee if plan.tasks[0].assignee in member_names else member_names[0]
        reviewer = next((name for name in member_names if name != creator), creator)
        tasks: list[Task] = []
        previous_task_id: str | None = None
        for index, step in enumerate(steps[:6], start=1):
            title = _trim_prompt_text(step, 120)
            is_review_step = bool(_REVIEW_TASK_RE.search(title))
            assignee = reviewer if is_review_step and has_build else creator
            task_id = f"t{index}"
            if chinese and is_review_step:
                done_when = "给出审查意见或通过结论。"
            elif chinese:
                done_when = f"完成本步骤要求的产出：{title}"
            elif is_review_step:
                done_when = "Review comments or approval are provided."
            else:
                done_when = f"The requested output for this step is completed: {title}"
            tasks.append(
                Task(
                    id=task_id,
                    title=title,
                    assignee=assignee,
                    depends_on=[previous_task_id] if previous_task_id else [],
                    done_when=done_when,
                )
            )
            previous_task_id = task_id

        return TaskPlan(
            version=1,
            strategy=Strategy.PLAN,
            goal=plan.goal,
            tasks=tasks,
        )

    def _build_prompt_messages(self, history: list[dict[str, Any]], user_content: str) -> list[dict[str, Any]]:
        history = self._with_system_context(history)
        if not any(message.get("kind") == "pinned_context" for message in history):
            pinned_context = _pinned_context_prompt_message(history, user_content)
            if pinned_context is not None:
                insert_at = 1 if history and history[0].get("role") == "system" else 0
                history = [*history[:insert_at], pinned_context, *history[insert_at:]]
        normalized = user_content.strip()
        if not normalized:
            return history
        for message in reversed(history):
            if message.get("role") == "user" and str(message.get("content", "")).strip() == normalized:
                return history
        return [*history, {"role": "user", "content": normalized, "sender": "User"}]

    def _with_system_context(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if any(message.get("sender") == "AgentHub" and message.get("role") == "system" for message in history):
            return history
        return [{"role": "system", "content": ARTIFACT_SYSTEM_PROMPT, "sender": "AgentHub"}, *history]

    async def _touch_session(self, session: ChatSession, preview: str) -> None:
        session.preview = preview[:160]
        session.last_active_at = datetime.utcnow()

    def _group_member_names(self, session: ChatSession) -> list[str]:
        return [
            name
            for name in list(session.agents or [])
            if name and name != "Orchestrator"
        ]

    def _mentioned_member_names(self, content: str, candidate_names: list[str]) -> list[str]:
        if "@" not in content:
            return []

        names = []
        for name in candidate_names:
            clean = str(name).strip()
            if clean and clean not in names:
                names.append(clean)

        ordered_names = sorted(names, key=len, reverse=True)
        mentioned: list[str] = []
        lower_content = content.lower()
        if any(f"@{alias.lower()}" in lower_content for alias in _MENTION_ALL_ALIASES):
            return []

        for match in re.finditer("@", content):
            start = match.end()
            for name in ordered_names:
                if not content.startswith(name, start):
                    continue
                end = start + len(name)
                if not self._is_mention_boundary(content, end):
                    continue
                if name not in mentioned:
                    mentioned.append(name)
                break
        return mentioned

    def _is_mention_boundary(self, content: str, index: int) -> bool:
        if index >= len(content):
            return True
        char = content[index]
        if char.isspace():
            return True
        if char in "，。！？、,.!?:：;；)]}）】":
            return True
        # Let Chinese prose continue immediately after an @ token, e.g. @BugWe请看.
        return "\u4e00" <= char <= "\u9fff"

    def _is_group_session(self, session: ChatSession, content: str) -> bool:
        if session.type == "group":
            return True
        return "@" in content

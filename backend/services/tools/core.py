from __future__ import annotations

import asyncio
import inspect
import json
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ToolPermission(str, Enum):
    READ = "read"
    WRITE_SESSION = "write_session"
    EXTERNAL = "external"
    DESTRUCTIVE = "destructive"
    LOCAL_FS = "local_fs"
    SHELL = "shell"


class ToolError(Exception):
    """Raised for validation, policy, or runtime failures in tool execution."""


TOOL_MODEL_DATA_CHAR_LIMIT = 8_000


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters_schema: dict[str, Any]
    permission: ToolPermission = ToolPermission.READ
    timeout_seconds: float = 30.0

    def to_openai_tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                # OpenAI-style function names do not allow dots; AgentHub keeps
                # dotted public names and maps them at the adapter boundary.
                "name": self.name.replace(".", "__"),
                "description": self.description,
                "parameters": self.parameters_schema,
            }
        }


@dataclass(slots=True)
class ToolInvocation:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    agent: str = ""
    task_id: str | None = None


@dataclass(slots=True)
class ToolResult:
    ok: bool
    content: str
    data: dict[str, Any] = field(default_factory=dict)
    artifact: dict[str, Any] | None = None
    deployment: dict[str, Any] | None = None
    error: str | None = None
    duration_ms: int = 0

    def summary(self, limit: int = 800) -> str:
        text = self.content or self.error or ""
        if len(text) <= limit:
            return text
        return f"{text[:limit].rstrip()}..."

    def to_model_message(self, invocation: ToolInvocation) -> dict[str, Any]:
        model_data = self._model_data()
        payload = {
            "ok": self.ok,
            "tool": invocation.name,
            "content": self.summary(),
            "data": model_data,
        }
        if self.artifact:
            payload["artifact"] = {
                key: self.artifact.get(key)
                for key in ("id", "type", "title", "filename", "language", "mimeType", "encoding")
                if self.artifact.get(key)
            }
        if self.deployment:
            payload["deployment"] = {
                key: self.deployment.get(key)
                for key in ("url", "status", "artifactId", "artifactTitle", "inline")
                if self.deployment.get(key) is not None
            }
        if self.error:
            payload["error"] = self.error
        return {
            "role": "tool",
            "tool_call_id": invocation.id,
            "name": invocation.name,
            "content": json.dumps(payload, ensure_ascii=False),
            "sender": "AgentHub",
        }

    def _model_data(self) -> dict[str, Any]:
        text = json.dumps(self.data, ensure_ascii=False)
        if len(text) <= TOOL_MODEL_DATA_CHAR_LIMIT:
            return self.data
        return _compact_tool_data(self.data)


@dataclass(slots=True)
class ToolContext:
    session_id: int
    message_id: int | None
    agent: str
    db_session: Any
    task_id: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    model_capabilities: dict[str, Any] = field(default_factory=dict)
    allowed_tool_names: set[str] | None = None


ToolHandler = Callable[[ToolContext, dict[str, Any]], ToolResult | Awaitable[ToolResult]]


class ToolRegistry:
    _ALIASES = {
        "artifact.create": "artifact.write",
        "artifact.update": "artifact.write",
    }

    def __init__(self) -> None:
        self._definitions: dict[str, ToolDefinition] = {}
        self._handlers: dict[str, ToolHandler] = {}

    def register(self, definition: ToolDefinition, handler: ToolHandler) -> None:
        if definition.name in self._definitions:
            raise ToolError(f"duplicate tool: {definition.name}")
        self._definitions[definition.name] = definition
        self._handlers[definition.name] = handler

    def get(self, name: str) -> ToolDefinition | None:
        return self._definitions.get(self.resolve_name(name))

    def resolve_name(self, name: str) -> str:
        candidate = str(name or "").strip()
        if candidate in self._definitions:
            return candidate
        return self._ALIASES.get(candidate, candidate)

    def tools(self, names: Iterable[str] | None = None) -> list[ToolDefinition]:
        if names is None:
            return list(self._definitions.values())
        allowed = {self.resolve_name(name) for name in names}
        return [definition for definition in self._definitions.values() if definition.name in allowed]

    def tool_names(self) -> list[str]:
        return list(self._definitions)

    def openai_tools(self, names: Iterable[str] | None = None) -> list[dict[str, Any]]:
        return [definition.to_openai_tool() for definition in self.tools(names)]

    async def call(self, context: ToolContext, invocation: ToolInvocation) -> ToolResult:
        tool_name = self.resolve_name(invocation.name)
        definition = self._definitions.get(tool_name)
        handler = self._handlers.get(tool_name)
        if definition is None or handler is None:
            raise ToolError(f"unknown tool: {invocation.name}")
        result = handler(context, invocation.arguments)
        if inspect.isawaitable(result):
            result = await result
        return result


class ToolExecutor:
    """Policy-aware tool executor with bounded runtime."""

    _DISABLED_PERMISSIONS = {
        ToolPermission.EXTERNAL,
        ToolPermission.DESTRUCTIVE,
        ToolPermission.LOCAL_FS,
        ToolPermission.SHELL,
    }

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        max_calls_per_message: int = 6,
        disabled_permissions: set[ToolPermission] | None = None,
    ) -> None:
        self.registry = registry
        self.max_calls_per_message = max_calls_per_message
        self.disabled_permissions = set(disabled_permissions or self._DISABLED_PERMISSIONS)
        self._calls_seen = 0

    def reset_counter(self) -> None:
        self._calls_seen = 0

    async def execute(self, context: ToolContext, invocation: ToolInvocation) -> ToolResult:
        definition = self.registry.get(invocation.name)
        if definition is None:
            raise ToolError(f"unknown tool: {invocation.name}")
        if context.allowed_tool_names is not None:
            allowed = {self.registry.resolve_name(name) for name in context.allowed_tool_names}
            if definition.name not in allowed:
                raise ToolError(f"tool not enabled for agent {context.agent}: {definition.name}")
        if definition.permission in self.disabled_permissions:
            raise ToolError(f"tool permission disabled for V1: {definition.permission.value}")
        self._calls_seen += 1
        if self._calls_seen > self.max_calls_per_message:
            raise ToolError(f"too many tool calls in one message: {self.max_calls_per_message}")

        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(
                self.registry.call(context, invocation),
                timeout=definition.timeout_seconds,
            )
        except TimeoutError as exc:
            raise ToolError(f"tool timed out after {definition.timeout_seconds:.0f}s") from exc
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(str(exc)) from exc
        result.duration_ms = max(1, round((time.perf_counter() - started) * 1000))
        return result


def compact_json(value: Any, *, limit: int = 1200) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}..."


def _compact_tool_data(data: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key, value in (data or {}).items():
        if key == "content" and isinstance(value, str):
            compact[key] = _clip_text(value, 2000)
            compact["content_truncated_for_model"] = True
            continue
        if key == "summary":
            compact[key] = value
            continue
        if key in {"id", "type", "title", "filename", "language", "mimeType", "encoding", "message_id", "read_mode", "range", "truncated", "next_cursor", "reason", "size_chars", "line_count", "model_capabilities", "native_file", "preview"}:
            compact[key] = value
            continue
        if isinstance(value, str):
            compact[key] = _clip_text(value, 800)
        elif isinstance(value, (int, float, bool)) or value is None:
            compact[key] = value
        elif isinstance(value, dict):
            compact[key] = _compact_nested(value, 2000)
        elif isinstance(value, list):
            compact[key] = value[:20]
    compact["model_data_truncated"] = True
    return compact


def _compact_nested(value: dict[str, Any], limit: int) -> dict[str, Any]:
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= limit:
        return value
    result: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(item, str):
            result[key] = _clip_text(item, 600)
        elif isinstance(item, list):
            result[key] = item[:12]
        else:
            result[key] = item
    result["truncated"] = True
    return result


def _clip_text(value: str, limit: int) -> str:
    return value if len(value) <= limit else f"{value[:limit].rstrip()}..."

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str = Field(validation_alias=AliasChoices("name", "title"), min_length=1, max_length=255)
    type: Literal["single", "group"] = "single"
    agents: list[str] = Field(default_factory=list)


class SessionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str | None = Field(
        default=None,
        validation_alias=AliasChoices("name", "title"),
        min_length=1,
        max_length=255,
    )
    status: Literal["active", "archived"] | None = None
    pinned: bool | None = None
    agents: list[str] | None = None


class MessageArtifactUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    artifact: dict[str, Any]


class MessageUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    pinned: bool | None = None


class MessageRegenerateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    user_message_id: int | None = Field(
        default=None,
        validation_alias=AliasChoices("user_message_id", "userMessageId"),
    )


class ApplyPatchRequest(BaseModel):
    """Apply a diff artifact against a base artifact in the same session.

    Either ``base_message_id`` (preferred — picks the artifact within that
    message) or ``base_text`` (caller-provided override) must be supplied.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    base_message_id: int | None = Field(
        default=None,
        validation_alias=AliasChoices("base_message_id", "baseMessageId"),
    )
    base_artifact_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("base_artifact_id", "baseArtifactId"),
    )
    base_text: str | None = Field(
        default=None,
        validation_alias=AliasChoices("base_text", "baseText"),
    )
    target_filename: str | None = Field(
        default=None,
        validation_alias=AliasChoices("target_filename", "targetFilename"),
    )


class ChatInboundMessage(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    session_id: int | None = Field(default=None, validation_alias=AliasChoices("session_id", "sessionId"))
    # Allow empty content when the user only attaches files/images.
    content: str = Field(default="")
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    reply_to_message_id: int | None = Field(
        default=None,
        validation_alias=AliasChoices("reply_to_message_id", "replyToMessageId"),
    )

    @model_validator(mode="after")
    def require_content_or_attachments(self) -> "ChatInboundMessage":
        if not (self.content or "").strip() and not self.attachments:
            raise ValueError("content or attachments required")
        return self


class AgentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str = Field(min_length=1, max_length=64)
    avatar: str = Field(default="🤖", min_length=1, max_length=32)
    description: str = Field(default="", max_length=500)
    tags: list[str] = Field(default_factory=list, max_length=8)
    provider: Literal["openai_compatible", "anthropic", "claude_code", "codex_cli", "gemini_cli"] = "openai_compatible"
    api_base: str = Field(default="", validation_alias=AliasChoices("api_base", "apiBase"), max_length=500)
    api_key: str = Field(default="", validation_alias=AliasChoices("api_key", "apiKey"), max_length=500)
    model: str = Field(default="", max_length=255)
    command_path: str = Field(default="", validation_alias=AliasChoices("command_path", "commandPath"), max_length=500)
    working_dir: str = Field(default="", validation_alias=AliasChoices("working_dir", "workingDir"), max_length=1000)
    system_prompt: str = Field(
        default="",
        validation_alias=AliasChoices("system_prompt", "systemPrompt"),
        max_length=4000,
    )
    tool_names: list[str] | None = Field(
        default=None,
        validation_alias=AliasChoices("tool_names", "toolNames"),
        max_length=32,
    )

    @model_validator(mode="after")
    def validate_provider_config(self) -> "AgentCreateRequest":
        # Anthropic always requires a real key. OpenAI-compatible endpoints
        # often run without auth (vLLM, Ollama, lm-studio, llama.cpp server),
        # so we only enforce api_base + model for that provider and let the
        # adapter substitute "EMPTY" when api_key is blank.
        if self.provider == "anthropic":
            if not self.api_base.strip() or not self.api_key.strip() or not self.model.strip():
                raise ValueError("Anthropic 需要 API Base、API Key 和底层模型名称")
        elif self.provider == "openai_compatible":
            if not self.api_base.strip() or not self.model.strip():
                raise ValueError("API Base 和底层模型名称不能为空")
        return self


class AgentConnectionTestRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    provider: Literal["openai_compatible", "anthropic", "claude_code", "codex_cli", "gemini_cli"] = "openai_compatible"
    api_base: str = Field(default="", validation_alias=AliasChoices("api_base", "apiBase"), max_length=500)
    api_key: str = Field(default="", validation_alias=AliasChoices("api_key", "apiKey"), max_length=500)
    model: str = Field(default="", max_length=255)


class AgentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    avatar: str | None = Field(default=None, min_length=1, max_length=32)
    description: str | None = Field(default=None, max_length=500)
    tags: list[str] | None = Field(default=None, max_length=8)
    provider: Literal["openai_compatible", "anthropic", "claude_code", "codex_cli", "gemini_cli"] | None = None
    api_base: str | None = Field(default=None, validation_alias=AliasChoices("api_base", "apiBase"), max_length=500)
    api_key: str | None = Field(default=None, validation_alias=AliasChoices("api_key", "apiKey"), max_length=500)
    model: str | None = Field(default=None, max_length=255)
    command_path: str | None = Field(default=None, validation_alias=AliasChoices("command_path", "commandPath"), max_length=500)
    working_dir: str | None = Field(default=None, validation_alias=AliasChoices("working_dir", "workingDir"), max_length=1000)
    system_prompt: str | None = Field(
        default=None,
        validation_alias=AliasChoices("system_prompt", "systemPrompt"),
        max_length=4000,
    )
    tool_names: list[str] | None = Field(
        default=None,
        validation_alias=AliasChoices("tool_names", "toolNames"),
        max_length=32,
    )


def avatar_for_sender(sender: str) -> str:
    """Resolve a sender name to an emoji \u2014 uses the agent registry."""
    from .agents.registry import avatar_for  # noqa: PLC0415  (lazy import to avoid circular deps)
    return avatar_for(sender)


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _is_demo_artifact(value: Any) -> bool:
    return isinstance(value, dict) and value.get("title") == "agenthub-preview.diff"


def _is_demo_deployment(value: Any) -> bool:
    return isinstance(value, dict) and value.get("url") == "https://preview.agenthub.local/live"


def serialize_reply_snapshot(message: Any) -> dict[str, Any]:
    return {
        "id": message.id,
        "sender": message.sender,
        "avatar": message.avatar,
        "content": (message.content or "")[:240],
        "is_user": bool(message.is_user),
        "has_artifact": bool(message.artifact),
        "has_attachments": bool(getattr(message, "attachments", None) or []),
        "created_at": _isoformat(getattr(message, "created_at", None)),
    }


def serialize_session(session: Any, preview: str | None = None) -> dict[str, Any]:
    agents = list(session.agents or [])
    return {
        "id": session.id,
        "name": session.name,
        "title": session.name,
        "type": session.type,
        "agents": agents,
        "preview": preview if preview is not None else getattr(session, "preview", ""),
        "unread": int(getattr(session, "unread", 0) or 0),
        "status": getattr(session, "status", "active") or "active",
        "pinned": bool(getattr(session, "pinned", False)),
        "archived_at": _isoformat(getattr(session, "archived_at", None)),
        "created_at": _isoformat(getattr(session, "created_at", None)),
        "last_active_at": _isoformat(getattr(session, "last_active_at", None)),
    }


def serialize_agent(agent: Any) -> dict[str, Any]:
    native_capabilities = getattr(agent, "native_capabilities", None) or []
    return {
        "name": agent.name,
        "avatar": agent.avatar,
        "description": agent.description,
        "provider": agent.provider,
        "model": getattr(agent, "model", ""),
        "tags": list(getattr(agent, "tags", []) or []),
        "apiBase": getattr(agent, "api_base", ""),
        "commandPath": getattr(agent, "command_path", ""),
        "workingDir": getattr(agent, "working_dir", ""),
        "systemPrompt": getattr(agent, "system_prompt", ""),
        "toolNames": (
            list(getattr(agent, "tool_names", []) or [])
            if getattr(agent, "tool_names", None) is not None
            else None
        ),
        "defaultToolNames": list(getattr(agent, "tool_names", []) or []),
        "nativeCapabilities": [dict(item) for item in native_capabilities],
        "groupChain": bool(getattr(agent, "group_chain", False)),
        "custom": bool(getattr(agent, "custom", False)),
    }


def serialize_message(message: Any) -> dict[str, Any]:
    artifact = message.artifact
    deployment = message.deployment
    attachments = getattr(message, "attachments", None) or []
    reasoning = getattr(message, "reasoning", None) or ""

    return {
        "id": message.id,
        "session_id": message.session_id,
        "sender": message.sender,
        "avatar": message.avatar,
        "content": message.content,
        "kind": getattr(message, "kind", "message") or "message",
        "task_id": getattr(message, "task_id", None),
        "is_user": bool(message.is_user),
        "task_status": message.task_status,
        "streaming": bool(getattr(message, "streaming", False)),
        "artifact": artifact,
        "deployment": deployment,
        "attachments": attachments,
        "reasoning": reasoning,
        "reply_to_message_id": getattr(message, "reply_to_message_id", None),
        "reply_snapshot": getattr(message, "reply_snapshot", None),
        "pinned": bool(getattr(message, "pinned", False)),
        "pinned_at": _isoformat(getattr(message, "pinned_at", None)),
        "created_at": _isoformat(getattr(message, "created_at", None)),
        "meta": getattr(message, "meta", None),
    }

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str = Field(validation_alias=AliasChoices("name", "title"), min_length=1, max_length=255)
    type: Literal["single", "group"] = "single"
    agents: list[str] = Field(default_factory=list)


class ChatInboundMessage(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    session_id: int | None = Field(default=None, validation_alias=AliasChoices("session_id", "sessionId"))
    content: str = Field(min_length=1)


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
        "created_at": _isoformat(getattr(session, "created_at", None)),
        "last_active_at": _isoformat(getattr(session, "last_active_at", None)),
    }


def serialize_message(message: Any) -> dict[str, Any]:
    artifact = message.artifact
    deployment = message.deployment

    return {
        "id": message.id,
        "session_id": message.session_id,
        "sender": message.sender,
        "avatar": message.avatar,
        "content": message.content,
        "is_user": bool(message.is_user),
        "task_status": message.task_status,
        "artifact": None if _is_demo_artifact(artifact) else artifact,
        "deployment": None if _is_demo_deployment(deployment) else deployment,
    }

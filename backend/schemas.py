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


SENDER_AVATARS: dict[str, str] = {
    "User": "\U0001F468\u200d\U0001F4BB",
    "Orchestrator": "\U0001F916",
    "Claude Code": "\U0001F985",
    "Codex": "\U0001F3A8",
}


def avatar_for_sender(sender: str) -> str:
    return SENDER_AVATARS.get(sender, "\U0001F464")


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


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
    return {
        "id": message.id,
        "session_id": message.session_id,
        "sender": message.sender,
        "avatar": message.avatar,
        "content": message.content,
        "is_user": bool(message.is_user),
        "task_status": message.task_status,
        "artifact": message.artifact,
        "deployment": message.deployment,
    }

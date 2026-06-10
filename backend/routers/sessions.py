from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.registry import list_agents
from ..database import get_db_session
from ..models import ChatMessage, ChatSession, CustomAgent
from ..schemas import (
    ApplyPatchRequest,
    MessageArtifactUpdateRequest,
    MessageRegenerateRequest,
    MessageUpdateRequest,
    SessionCreateRequest,
    SessionUpdateRequest,
    avatar_for_sender,
    serialize_message,
    serialize_session,
)
from .chat import dispatcher, manager
from ..services.patches import (
    apply_file_diff,
    hunk_result_to_dict,
    parse_unified_diff,
)

router = APIRouter()


async def _enabled_agent_names(db_session: AsyncSession) -> set[str]:
    names = {agent.name for agent in list_agents(enabled_only=True)}
    result = await db_session.execute(
        select(CustomAgent.name).where(CustomAgent.enabled.is_(True))
    )
    names.update(result.scalars().all())
    return names


async def _normalize_session_agents(
    db_session: AsyncSession,
    session_type: Literal["single", "group"],
    agents: list[str] | None,
) -> list[str]:
    defaults = ["Orchestrator", "BugWe", "Claude", "Codex"] if session_type == "group" else ["BugWe"]
    raw_agents = agents if agents is not None else defaults
    cleaned: list[str] = []
    for item in raw_agents:
        name = str(item).strip()
        if name and name not in cleaned:
            cleaned.append(name)

    if session_type == "group":
        member_names = [name for name in cleaned if name != "Orchestrator"]
        if not member_names:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Group chat requires at least one member")
        cleaned = ["Orchestrator", *member_names]
    elif not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Single chat requires an agent")

    enabled_names = await _enabled_agent_names(db_session)
    invalid = [name for name in cleaned if name not in enabled_names]
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown or disabled agents: {', '.join(invalid)}",
        )
    return cleaned


def _single_session_agent(session: ChatSession) -> str | None:
    if session.type != "single":
        return None
    for name in list(session.agents or []):
        clean = str(name).strip()
        if clean:
            return clean
    return None


def _pinned_scope_for_session(session: ChatSession):
    agent_name = _single_session_agent(session)
    if not agent_name:
        return (ChatMessage.session_id == session.id,)
    return (
        ChatSession.type == "single",
    )


def _session_has_agent(session: ChatSession, agent_name: str | None) -> bool:
    if not agent_name:
        return True
    return agent_name in [str(name).strip() for name in list(session.agents or [])]


def _serialize_message_with_session(message: ChatMessage, session: ChatSession) -> dict[str, Any]:
    return {
        **serialize_message(message),
        "session_name": session.name,
        "session_type": session.type,
        "session_agents": list(session.agents or []),
    }


@router.get("/sessions")
async def list_sessions(db_session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    stmt = select(ChatSession).order_by(
        ChatSession.pinned.desc(),
        ChatSession.last_active_at.desc(),
        ChatSession.created_at.desc(),
        ChatSession.id.desc(),
    )
    result = await db_session.execute(stmt)
    sessions = []
    for session in result.scalars().all():
        sessions.append(serialize_session(session))
    return sessions


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(
    data: SessionCreateRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    agents = await _normalize_session_agents(db_session, data.type, data.agents or None)
    now = datetime.utcnow()
    session = ChatSession(
        name=data.name,
        type=data.type,
        agents=agents,
        preview="",
        unread=0,
        created_at=now,
        last_active_at=now,
    )
    db_session.add(session)
    await db_session.commit()
    await db_session.refresh(session)
    return serialize_session(session)


@router.get("/sessions/{session_id}/messages")
async def get_messages(
    session_id: int,
    query: str = Query(default="", max_length=200),
    pinned: bool = Query(default=False),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    session = await db_session.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if pinned:
        stmt = (
            select(ChatMessage, ChatSession)
            .join(ChatSession, ChatMessage.session_id == ChatSession.id)
            .where(ChatMessage.pinned.is_(True), *_pinned_scope_for_session(session))
        )
    else:
        stmt = select(ChatMessage).where(ChatMessage.session_id == session_id)
    if query.strip():
        like = f"%{query.strip()}%"
        stmt = stmt.where(or_(ChatMessage.content.ilike(like), ChatMessage.sender.ilike(like)))
    if pinned:
        stmt = stmt.order_by(ChatMessage.pinned_at.desc(), ChatMessage.id.desc())
    else:
        stmt = stmt.order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
    result = await db_session.execute(stmt)
    if pinned:
        agent_name = _single_session_agent(session)
        return [
            _serialize_message_with_session(message, owner)
            for message, owner in result.all()
            if _session_has_agent(owner, agent_name)
        ]
    return [serialize_message(message) for message in result.scalars().all()]


@router.patch("/sessions/{session_id}")
async def update_session(
    session_id: int,
    data: SessionUpdateRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    session = await db_session.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if data.name is None and data.status is None and data.pinned is None and data.agents is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No session updates provided")

    now = datetime.utcnow()
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session name cannot be empty")
        session.name = name
        session.last_active_at = now
    if data.status is not None:
        session.status = data.status
        session.archived_at = now if data.status == "archived" else None
        session.last_active_at = now
    if data.pinned is not None:
        session.pinned = data.pinned
    if data.agents is not None:
        session.agents = await _normalize_session_agents(db_session, session.type, data.agents)
        session.last_active_at = now
    await db_session.commit()
    await db_session.refresh(session)
    return serialize_session(session)


@router.get("/messages/pinned")
async def get_pinned_messages(
    session_id: int | None = Query(default=None),
    agent: str = Query(default="", max_length=64),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    filters: list[Any] = [ChatMessage.pinned.is_(True)]
    if session_id is not None:
        session = await db_session.get(ChatSession, session_id)
        if session is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
        agent_name = _single_session_agent(session)
        filters.extend(_pinned_scope_for_session(session))
    elif agent.strip():
        agent_name = agent.strip()
        filters.append(ChatSession.type == "single")
    else:
        agent_name = None

    stmt = (
        select(ChatMessage, ChatSession)
        .join(ChatSession, ChatMessage.session_id == ChatSession.id)
        .where(*filters)
        .order_by(ChatMessage.pinned_at.desc(), ChatMessage.id.desc())
    )
    result = await db_session.execute(stmt)
    return [
        _serialize_message_with_session(message, session)
        for message, session in result.all()
        if _session_has_agent(session, agent_name)
    ]


@router.patch("/messages/{message_id}/artifact")
async def update_message_artifact(
    message_id: int,
    data: MessageArtifactUpdateRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    message = await db_session.get(ChatMessage, message_id)
    if message is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    if message.is_user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User messages cannot store artifacts")

    message.artifact = data.artifact
    await db_session.commit()
    await db_session.refresh(message)
    return serialize_message(message)


@router.patch("/messages/{message_id}")
async def update_message(
    message_id: int,
    data: MessageUpdateRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    message = await db_session.get(ChatMessage, message_id)
    if message is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    if data.pinned is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No message updates provided")

    message.pinned = data.pinned
    message.pinned_at = datetime.utcnow() if data.pinned else None
    await db_session.commit()
    await db_session.refresh(message)
    serialized = serialize_message(message)
    await manager.broadcast_session(message.session_id, serialized)
    return serialized


@router.post("/sessions/{session_id}/messages/{message_id}/regenerate")
async def regenerate_message(
    session_id: int,
    message_id: int,
    data: MessageRegenerateRequest | None = None,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    session = await db_session.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    target = await db_session.get(ChatMessage, message_id)
    if target is None or target.session_id != session_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    requested_user_id = data.user_message_id if data else None
    user_message, messages_to_delete = await _messages_to_regenerate(db_session, session_id, target, requested_user_id)
    removed_ids: list[int] = []
    for message in messages_to_delete:
        removed_ids.append(message.id)
        await db_session.delete(message)

    session.preview = user_message.content[:160] if user_message.content else session.preview
    session.last_active_at = datetime.utcnow()
    await db_session.commit()

    for removed_id in removed_ids:
        await manager.broadcast_session(session_id, {"type": "message_deleted", "session_id": session_id, "id": removed_id})
    await manager.broadcast_session(session_id, {"type": "regenerate_started", "session_id": session_id, "from_message_id": user_message.id})

    await dispatcher.handle_message(session_id, user_message.content or "", db_session)
    return {"ok": True, "session_id": session_id, "from_message_id": user_message.id, "removed_message_ids": removed_ids}


def _iter_artifact_items(artifact: Any) -> list[dict[str, Any]]:
    if not isinstance(artifact, dict):
        return []
    if artifact.get("type") == "collection" and isinstance(artifact.get("items"), list):
        return [item for item in artifact["items"] if isinstance(item, dict)]
    return [artifact]


async def _messages_to_regenerate(
    db_session: AsyncSession,
    session_id: int,
    target: ChatMessage,
    requested_user_id: int | None = None,
) -> tuple[ChatMessage, list[ChatMessage]]:
    user_message: ChatMessage | None = None
    if target.is_user and requested_user_id is None:
        user_message = target
    elif requested_user_id is not None:
        user_message = await db_session.get(ChatMessage, requested_user_id)
        if user_message is None or user_message.session_id != session_id or not user_message.is_user:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="user_message_id is invalid for this session")
    else:
        stmt = (
            select(ChatMessage)
            .where(
                ChatMessage.session_id == session_id,
                ChatMessage.is_user.is_(True),
                ChatMessage.id < target.id,
            )
            .order_by(ChatMessage.id.desc())
            .limit(1)
        )
        result = await db_session.execute(stmt)
        user_message = result.scalar_one_or_none()

    if user_message is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No user message found to regenerate from")

    cutoff_id = user_message.id + 1
    delete_stmt = (
        select(ChatMessage)
        .where(
            ChatMessage.session_id == session_id,
            ChatMessage.id >= cutoff_id,
        )
        .order_by(ChatMessage.id.asc())
    )
    delete_result = await db_session.execute(delete_stmt)
    return user_message, list(delete_result.scalars().all())


def _artifact_body(artifact: dict[str, Any]) -> str:
    return str(artifact.get("code") or artifact.get("content") or "")


def _pick_diff_artifact(message_artifact: Any) -> dict[str, Any] | None:
    for item in _iter_artifact_items(message_artifact):
        if item.get("type") == "diff":
            return item
    return None


def _pick_base_artifact(
    message_artifact: Any,
    artifact_id: str | None,
    filename_hint: str | None,
) -> dict[str, Any] | None:
    items = _iter_artifact_items(message_artifact)
    # Explicit id wins.
    if artifact_id:
        for item in items:
            if str(item.get("id", "")) == artifact_id:
                return item
    # Otherwise match by filename if we have a hint.
    if filename_hint:
        for item in items:
            if item.get("type") in {"code", "file", "html"} and str(item.get("filename") or "") == filename_hint:
                return item
    # Fall back to the first non-diff artifact in the message.
    for item in items:
        if item.get("type") in {"code", "file", "html"}:
            return item
    return None


async def _resolve_base_from_history(
    db_session: AsyncSession,
    session_id: int,
    before_message_id: int,
    target_filename: str | None,
) -> tuple[dict[str, Any], "ChatMessage"] | None:
    """Walk backwards through the session history to find a base artifact."""
    stmt = (
        select(ChatMessage)
        .where(
            ChatMessage.session_id == session_id,
            ChatMessage.id < before_message_id,
            ChatMessage.is_user.is_(False),
        )
        .order_by(ChatMessage.id.desc())
    )
    result = await db_session.execute(stmt)
    for message in result.scalars().all():
        candidate = _pick_base_artifact(message.artifact, None, target_filename)
        if candidate is not None:
            return candidate, message
    return None


@router.post("/messages/{message_id}/apply-patch")
async def apply_patch_endpoint(
    message_id: int,
    data: ApplyPatchRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Apply the diff carried by ``message_id`` to a base artifact.

    The base is looked up in this order:

    1. ``base_text`` if provided (caller override).
    2. ``base_message_id`` + ``base_artifact_id`` if provided.
    3. The latest assistant message in the same session before ``message_id``
       that carries a code/file/html artifact matching the diff's
       ``+++ b/<filename>`` line.

    A successful apply inserts a new assistant message into the session with
    the patched artifact. A partial/failed apply does not insert anything; the
    caller decides whether to retry with overrides or download the .rej.
    """
    diff_message = await db_session.get(ChatMessage, message_id)
    if diff_message is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Diff message not found")

    diff_artifact = _pick_diff_artifact(diff_message.artifact)
    if diff_artifact is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message does not carry a diff artifact")

    diff_text = _artifact_body(diff_artifact)
    parsed_files = parse_unified_diff(diff_text)
    if not parsed_files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Diff payload could not be parsed")

    file_diff = parsed_files[0]
    target_filename = data.target_filename or file_diff.new_path or file_diff.old_path or None

    # Resolve base text + provenance.
    base_text: str | None = data.base_text
    base_message: ChatMessage | None = None
    base_artifact: dict[str, Any] | None = None

    if base_text is None and data.base_message_id is not None:
        base_message = await db_session.get(ChatMessage, data.base_message_id)
        if base_message is None or base_message.session_id != diff_message.session_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="base_message_id is invalid for this session")
        base_artifact = _pick_base_artifact(base_message.artifact, data.base_artifact_id, target_filename)
        if base_artifact is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Specified base message has no applicable artifact")
        base_text = _artifact_body(base_artifact)

    if base_text is None:
        resolved = await _resolve_base_from_history(
            db_session,
            diff_message.session_id,
            message_id,
            target_filename,
        )
        if resolved is None:
            return {
                "status": "no_base",
                "message": "未在会话历史中找到可应用的基础文件",
                "targetFilename": target_filename,
                "successfulHunks": [],
                "failedHunks": [],
                "rejText": "",
                "patchedMessageId": None,
            }
        base_artifact, base_message = resolved
        base_text = _artifact_body(base_artifact)

    result = apply_file_diff(base_text, file_diff)

    response: dict[str, Any] = {
        "status": "applied" if result.fully_applied else ("partial" if result.successful_hunks else "conflict"),
        "targetFilename": target_filename,
        "successfulHunks": [hunk_result_to_dict(h) for h in result.successful_hunks],
        "failedHunks": [hunk_result_to_dict(h) for h in result.failed_hunks],
        "rejText": result.rej_text,
        "patchedText": result.patched_text,
        "baseMessageId": base_message.id if base_message else None,
        "baseArtifactId": (base_artifact or {}).get("id") if base_artifact else None,
        "patchedMessageId": None,
        "patchedArtifact": None,
    }

    if not result.fully_applied:
        # Do not persist a partial patch; let the user retry or save the .rej.
        return response

    # Build a patched artifact (new code artifact, preserving filename + language)
    base_artifact = base_artifact or {}
    patched_artifact = {
        "id": f"patched-{message_id}",
        "type": base_artifact.get("type") or "code",
        "title": f"{base_artifact.get('title') or target_filename or 'patched'} (patched)",
        "filename": base_artifact.get("filename") or target_filename or "patched.txt",
        "language": base_artifact.get("language") or "",
        "code": result.patched_text,
    }
    if base_artifact.get("mimeType"):
        patched_artifact["mimeType"] = base_artifact["mimeType"]

    summary = (
        f"已将 {len(result.successful_hunks)} 个 hunk 应用到 "
        f"{patched_artifact['filename']}，生成新版本。"
    )

    patched_message = ChatMessage(
        session_id=diff_message.session_id,
        sender="AgentHub",
        avatar=avatar_for_sender("AgentHub"),
        content=summary,
        is_user=False,
        task_status=None,
        artifact=patched_artifact,
        deployment=None,
    )
    db_session.add(patched_message)
    await db_session.commit()
    await db_session.refresh(patched_message)

    response["patchedMessageId"] = patched_message.id
    response["patchedArtifact"] = patched_artifact
    response["patchedMessage"] = serialize_message(patched_message)
    return response


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_session(
    session_id: int,
    db_session: AsyncSession = Depends(get_db_session),
) -> Response:
    session = await db_session.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    await db_session.delete(session)
    await db_session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

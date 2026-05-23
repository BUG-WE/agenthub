from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..models import ChatMessage, ChatSession
from ..schemas import MessageArtifactUpdateRequest, SessionCreateRequest, SessionUpdateRequest, serialize_message, serialize_session

router = APIRouter()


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
    agents = data.agents or (["Orchestrator", "BugWe", "Claude", "Codex"] if data.type == "group" else ["BugWe"])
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
    db_session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    session = await db_session.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    stmt = select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
    result = await db_session.execute(stmt)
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

    if data.status is None and data.pinned is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No session updates provided")

    now = datetime.utcnow()
    if data.status is not None:
        session.status = data.status
        session.archived_at = now if data.status == "archived" else None
        session.last_active_at = now
    if data.pinned is not None:
        session.pinned = data.pinned
    await db_session.commit()
    await db_session.refresh(session)
    return serialize_session(session)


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

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ..database import AsyncSessionLocal
from ..models import ChatMessage, ChatSession
from ..schemas import ChatInboundMessage, avatar_for_sender, serialize_message, serialize_reply_snapshot
from ..services.dispatcher import AgentDispatcher

router = APIRouter()
logger = logging.getLogger(__name__)


class ConnectionManager:
    """Tracks WebSocket connections and which sessions each is subscribed to.

    A single connection can subscribe to many sessions at once, so the frontend
    can keep receiving background-task updates after the user switches views.
    Broadcasts are routed by session_id and fan out to every connection that
    subscribes to it.
    """

    def __init__(self) -> None:
        self._connections: dict[int, WebSocket] = {}
        self._session_to_conns: dict[int, set[int]] = {}
        self._conn_to_sessions: dict[int, set[int]] = {}
        self._in_flight: dict[int, set[asyncio.Task[Any]]] = {}

    async def connect(self, websocket: WebSocket) -> int:
        await websocket.accept()
        connection_id = id(websocket)
        self._connections[connection_id] = websocket
        self._conn_to_sessions[connection_id] = set()
        self._in_flight[connection_id] = set()
        return connection_id

    async def disconnect(self, websocket: WebSocket) -> None:
        connection_id = id(websocket)
        self._connections.pop(connection_id, None)

        sessions = self._conn_to_sessions.pop(connection_id, set())
        for session_id in sessions:
            conns = self._session_to_conns.get(session_id)
            if conns is None:
                continue
            conns.discard(connection_id)
            if not conns:
                self._session_to_conns.pop(session_id, None)

        tasks = self._in_flight.pop(connection_id, set())
        for task in tasks:
            if not task.done():
                task.cancel()

    def subscribe(self, websocket: WebSocket, session_id: int) -> None:
        connection_id = id(websocket)
        if connection_id not in self._connections:
            return
        self._conn_to_sessions.setdefault(connection_id, set()).add(session_id)
        self._session_to_conns.setdefault(session_id, set()).add(connection_id)

    def unsubscribe(self, websocket: WebSocket, session_id: int) -> None:
        connection_id = id(websocket)
        sessions = self._conn_to_sessions.get(connection_id)
        if sessions is not None:
            sessions.discard(session_id)
        conns = self._session_to_conns.get(session_id)
        if conns is not None:
            conns.discard(connection_id)
            if not conns:
                self._session_to_conns.pop(session_id, None)

    def track_task(self, connection_id: int, task: asyncio.Task[Any]) -> None:
        bucket = self._in_flight.setdefault(connection_id, set())
        bucket.add(task)
        task.add_done_callback(bucket.discard)

    async def broadcast_session(self, session_id: int, payload: dict[str, Any]) -> None:
        connection_ids = list(self._session_to_conns.get(session_id, set()))
        for connection_id in connection_ids:
            websocket = self._connections.get(connection_id)
            if websocket is None:
                continue
            try:
                await websocket.send_json(payload)
            except Exception:
                # Drop this connection; do not raise, other broadcasts must continue.
                await self.disconnect(websocket)


manager = ConnectionManager()
dispatcher = AgentDispatcher(manager=manager)


async def _send_error(websocket: WebSocket, message: str, *, session_id: int | None = None, detail: Any | None = None) -> None:
    payload: dict[str, Any] = {"type": "error", "message": message}
    if session_id is not None:
        payload["session_id"] = session_id
    if detail is not None:
        payload["detail"] = detail if isinstance(detail, str) else str(detail)
    try:
        await websocket.send_json(payload)
    except Exception:
        pass


async def _persist_user_message(
    session_id: int,
    content: str,
    attachments: list[dict[str, Any]] | None = None,
    reply_to_message_id: int | None = None,
) -> ChatSession | None:
    """Insert the user message and return the session row for downstream broadcast."""
    async with AsyncSessionLocal() as db_session:
        session = await db_session.get(ChatSession, session_id)
        if session is None:
            return None

        reply_snapshot = None
        if reply_to_message_id is not None:
            replied = await db_session.get(ChatMessage, reply_to_message_id)
            if replied is None or replied.session_id != session_id:
                raise ValueError("reply_to_message_id is invalid for this session")
            reply_snapshot = serialize_reply_snapshot(replied)

        user_message = ChatMessage(
            session_id=session_id,
            sender="User",
            avatar=avatar_for_sender("User"),
            content=content,
            is_user=True,
            attachments=attachments or None,
            reply_to_message_id=reply_to_message_id,
            reply_snapshot=reply_snapshot,
        )
        db_session.add(user_message)
        # Preview text falls back to attachment summary when the user only sent files.
        if content:
            session.preview = content[:160]
        elif attachments:
            names = ", ".join(a.get("filename", "file") for a in attachments[:3])
            session.preview = f"[附件] {names}"[:160]
        if getattr(session, "status", "active") == "archived":
            session.status = "active"
            session.archived_at = None
        session.last_active_at = datetime.utcnow()
        await db_session.flush()

        await manager.broadcast_session(session_id, serialize_message(user_message))
        await db_session.commit()
        return session


async def _run_agent_task(session_id: int, content: str) -> None:
    """Run dispatcher.handle_message inside its own DB session.

    Each enqueued user message becomes an independent asyncio task so the
    WebSocket loop is free to accept the next message immediately. Errors are
    broadcast back to every subscriber of this session.
    """
    try:
        async with AsyncSessionLocal() as db_session:
            await dispatcher.handle_message(session_id, content, db_session)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # pragma: no cover - defensive broadcast
        logger.exception("dispatcher.handle_message failed for session=%s", session_id)
        await manager.broadcast_session(
            session_id,
            {
                "type": "error",
                "session_id": session_id,
                "message": "Agent task failed",
                "detail": str(exc),
            },
        )


@router.websocket("/ws/chat")
async def websocket_endpoint(websocket: WebSocket, session_id: int | None = None) -> None:
    """Accept a WS connection and serve multi-session, multi-task interactions.

    Protocol (JSON over text frames):
      Inbound from client:
        {"type": "subscribe",   "session_id": <int>}
        {"type": "unsubscribe", "session_id": <int>}
        {"type": "message",     "session_id": <int>, "content": <str>}  (default type)
      Outbound to client:
        serialized ChatMessage with the originating session_id, plus
        {"type": "subscribed"/"unsubscribed", "session_id": ...} acks.
    """
    connection_id = await manager.connect(websocket)

    # Backwards-compatible auto-subscription via query parameter.
    if session_id is not None:
        manager.subscribe(websocket, session_id)

    try:
        while True:
            raw_payload = await websocket.receive_text()
            try:
                payload = json.loads(raw_payload)
            except json.JSONDecodeError:
                await _send_error(websocket, "Invalid JSON payload")
                continue

            msg_type = str(payload.get("type", "message")).lower()

            if msg_type == "subscribe":
                target = payload.get("session_id")
                if not isinstance(target, int):
                    await _send_error(websocket, "subscribe requires int session_id")
                    continue
                manager.subscribe(websocket, target)
                await websocket.send_json({"type": "subscribed", "session_id": target})
                continue

            if msg_type == "unsubscribe":
                target = payload.get("session_id")
                if not isinstance(target, int):
                    await _send_error(websocket, "unsubscribe requires int session_id")
                    continue
                manager.unsubscribe(websocket, target)
                await websocket.send_json({"type": "unsubscribed", "session_id": target})
                continue

            # Default: a chat message
            try:
                inbound = ChatInboundMessage.model_validate(payload)
            except ValidationError as exc:
                await _send_error(websocket, "Invalid chat payload", detail=exc.errors())
                continue

            active_session_id = inbound.session_id or session_id
            if active_session_id is None:
                await _send_error(websocket, "session_id is required")
                continue

            content = inbound.content.strip()
            attachments = inbound.attachments or []
            if not content and not attachments:
                await _send_error(websocket, "content or attachments required", session_id=active_session_id)
                continue

            # Make sure this connection is subscribed before broadcast/dispatch.
            manager.subscribe(websocket, active_session_id)

            try:
                session = await _persist_user_message(
                    active_session_id,
                    content,
                    attachments,
                    inbound.reply_to_message_id,
                )
            except ValueError as exc:
                await _send_error(websocket, str(exc), session_id=active_session_id)
                continue
            if session is None:
                await _send_error(websocket, "Session not found", session_id=active_session_id)
                continue

            # The user message (with content + attachments) is already persisted.
            # The dispatcher's `_build_prompt_messages` matches by content against
            # the last user row, so passing the same raw `content` (even empty)
            # avoids appending a duplicate synthetic user turn.
            dispatch_content = content

            # Fire-and-forget: dispatcher runs concurrently in its own DB session.
            # The WS loop returns immediately to accept the next inbound message,
            # so users can interleave prompts across many sessions and queue
            # multiple tasks against the same session.
            task = asyncio.create_task(
                _run_agent_task(active_session_id, dispatch_content),
                name=f"agent-task[session={active_session_id}]",
            )
            manager.track_task(connection_id, task)

    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket)

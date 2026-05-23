from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ..database import AsyncSessionLocal
from ..models import ChatMessage, ChatSession
from ..schemas import ChatInboundMessage, avatar_for_sender, serialize_message
from ..services.dispatcher import AgentDispatcher

router = APIRouter()


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[int, WebSocket] = {}
        self._session_bindings: dict[int, set[int]] = {}
        self._reverse_bindings: dict[int, int] = {}

    async def connect(self, websocket: WebSocket, session_id: int | None = None) -> None:
        await websocket.accept()
        connection_id = id(websocket)
        self._connections[connection_id] = websocket
        if session_id is not None:
            await self.bind_session(websocket, session_id)

    async def disconnect(self, websocket: WebSocket) -> None:
        connection_id = id(websocket)
        session_id = self._reverse_bindings.pop(connection_id, None)
        self._connections.pop(connection_id, None)
        if session_id is None:
            return
        connections = self._session_bindings.get(session_id)
        if connections is None:
            return
        connections.discard(connection_id)
        if not connections:
            self._session_bindings.pop(session_id, None)

    async def bind_session(self, websocket: WebSocket, session_id: int) -> None:
        connection_id = id(websocket)
        previous_session = self._reverse_bindings.get(connection_id)
        if previous_session is not None and previous_session != session_id:
            previous_connections = self._session_bindings.get(previous_session)
            if previous_connections is not None:
                previous_connections.discard(connection_id)
                if not previous_connections:
                    self._session_bindings.pop(previous_session, None)

        self._reverse_bindings[connection_id] = session_id
        self._session_bindings.setdefault(session_id, set()).add(connection_id)

    async def send_personal_message(self, websocket: WebSocket, message: dict[str, Any]) -> None:
        await websocket.send_json(message)

    async def broadcast_session(self, session_id: int, payload: dict[str, Any]) -> None:
        connection_ids = list(self._session_bindings.get(session_id, set()))
        for connection_id in connection_ids:
            websocket = self._connections.get(connection_id)
            if websocket is None:
                continue
            try:
                await websocket.send_json(payload)
            except Exception:
                await self.disconnect(websocket)


manager = ConnectionManager()
dispatcher = AgentDispatcher(manager=manager)


@router.websocket("/ws/chat")
async def websocket_endpoint(websocket: WebSocket, session_id: int | None = None) -> None:
    await manager.connect(websocket, session_id)
    try:
        while True:
            raw_payload = await websocket.receive_text()
            try:
                payload = json.loads(raw_payload)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "message": "Invalid JSON payload"})
                continue

            try:
                inbound = ChatInboundMessage.model_validate(payload)
            except ValidationError as exc:
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": "Invalid chat payload",
                        "errors": exc.errors(),
                    }
                )
                continue

            active_session_id = inbound.session_id or session_id
            if active_session_id is None:
                await websocket.send_json({"type": "error", "message": "session_id is required"})
                continue

            content = inbound.content.strip()
            if not content:
                await websocket.send_json({"type": "error", "message": "content cannot be empty"})
                continue

            async with AsyncSessionLocal() as db_session:
                try:
                    session = await db_session.get(ChatSession, active_session_id)
                    if session is None:
                        await websocket.send_json({"type": "error", "message": "Session not found"})
                        continue

                    await manager.bind_session(websocket, active_session_id)

                    user_message = ChatMessage(
                        session_id=active_session_id,
                        sender="User",
                        avatar=avatar_for_sender("User"),
                        content=content,
                        is_user=True,
                    )
                    db_session.add(user_message)
                    session.preview = content[:160]
                    if getattr(session, "status", "active") == "archived":
                        session.status = "active"
                        session.archived_at = None
                    session.last_active_at = datetime.utcnow()
                    await db_session.flush()
                    await manager.broadcast_session(active_session_id, serialize_message(user_message))
                    await db_session.commit()

                    await dispatcher.handle_message(active_session_id, content, db_session)
                except Exception as exc:
                    await db_session.rollback()
                    await websocket.send_json(
                        {
                            "type": "error",
                            "message": "Failed to process message",
                            "detail": str(exc),
                        }
                    )

    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket)

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
import json
import uuid
import aiosqlite
from database import DB_PATH
from services.dispatcher import dispatch_message

router = APIRouter()


@router.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)

            # Save user message
            msg_id = str(uuid.uuid4())
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "INSERT INTO messages (id, session_id, role, content) VALUES (?, ?, ?, ?)",
                    (msg_id, session_id, "user", msg["content"]),
                )
                await db.commit()

            # Dispatch to agent(s) and stream back
            async for chunk in dispatch_message(session_id, msg):
                await websocket.send_text(json.dumps(chunk))

    except WebSocketDisconnect:
        pass

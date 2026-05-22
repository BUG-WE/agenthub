from fastapi import APIRouter
from pydantic import BaseModel
import uuid
import json
import aiosqlite
from database import DB_PATH

router = APIRouter()


class SessionCreate(BaseModel):
    title: str
    type: str = "single"
    agents: list[str] = []


@router.get("/sessions")
async def list_sessions():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM sessions ORDER BY created_at DESC")
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


@router.post("/sessions")
async def create_session(data: SessionCreate):
    sid = str(uuid.uuid4())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO sessions (id, title, type, agents) VALUES (?, ?, ?, ?)",
            (sid, data.title, data.type, json.dumps(data.agents)),
        )
        await db.commit()
    return {"id": sid, "title": data.title, "type": data.type, "agents": data.agents}


@router.get("/sessions/{session_id}/messages")
async def get_messages(session_id: str):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

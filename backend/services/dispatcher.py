import json
import uuid
import aiosqlite
from database import DB_PATH
from adapters.openai_adapter import call_model_stream


async def dispatch_message(session_id: str, msg: dict):
    """Route message to single agent or orchestrator based on session type."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
        session = dict(await cursor.fetchone())

    agents = json.loads(session["agents"]) if session["agents"] else []
    mentioned = msg.get("mentions", [])

    if session["type"] == "group" and len(mentioned) > 0:
        # Group chat: orchestrator then sub-agents
        async for chunk in _group_dispatch(session_id, msg, mentioned):
            yield chunk
    else:
        # Single chat: direct to one agent
        agent_name = agents[0] if agents else "assistant"
        async for chunk in _single_dispatch(session_id, msg, agent_name):
            yield chunk


async def _single_dispatch(session_id: str, msg: dict, agent_name: str):
    full_reply = ""
    async for token in call_model_stream(msg["content"]):
        full_reply += token
        yield {"type": "stream", "agent": agent_name, "token": token}

    yield {"type": "done", "agent": agent_name}

    # Save agent reply
    msg_id = str(uuid.uuid4())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO messages (id, session_id, role, agent_name, content) VALUES (?, ?, ?, ?, ?)",
            (msg_id, session_id, "assistant", agent_name, full_reply),
        )
        await db.commit()


async def _group_dispatch(session_id: str, msg: dict, mentioned: list[str]):
    # Step 1: Orchestrator plans
    plan_prompt = f"用户说：{msg['content']}\n被@的Agent有：{', '.join(mentioned)}\n请简要拆解任务，说明每个Agent负责什么，用一两句话概括。"
    full_plan = ""
    async for token in call_model_stream(plan_prompt):
        full_plan += token
        yield {"type": "stream", "agent": "orchestrator", "token": token}
    yield {"type": "done", "agent": "orchestrator"}

    # Save orchestrator message
    msg_id = str(uuid.uuid4())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO messages (id, session_id, role, agent_name, content) VALUES (?, ?, ?, ?, ?)",
            (msg_id, session_id, "assistant", "orchestrator", full_plan),
        )
        await db.commit()

    # Step 2: Chain sub-agents
    for agent in mentioned:
        sub_prompt = f"你是{agent}。任务背景：{msg['content']}\n协调器安排：{full_plan}\n请完成你负责的部分。"
        full_reply = ""
        async for token in call_model_stream(sub_prompt):
            full_reply += token
            yield {"type": "stream", "agent": agent, "token": token}
        yield {"type": "done", "agent": agent}

        msg_id = str(uuid.uuid4())
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT INTO messages (id, session_id, role, agent_name, content) VALUES (?, ?, ?, ?, ?)",
                (msg_id, session_id, "assistant", agent, full_reply),
            )
            await db.commit()

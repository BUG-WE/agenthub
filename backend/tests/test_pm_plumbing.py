import asyncio

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend import database
from backend.models import Base, ChatMessage, ChatSession
from backend.schemas import serialize_message
from backend.services.dispatcher import AgentDispatcher


class _Manager:
    def __init__(self):
        self.payloads = []

    async def broadcast_session(self, session_id, payload):
        self.payloads.append((session_id, payload))


def test_kind_migration(tmp_path, monkeypatch):
    async def run():
        db_path = tmp_path / "legacy.db"
        test_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
        monkeypatch.setattr(database, "engine", test_engine)

        async with test_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id INTEGER NOT NULL,
                        sender VARCHAR(64) NOT NULL,
                        avatar VARCHAR(16) NOT NULL,
                        content TEXT NOT NULL DEFAULT '',
                        is_user BOOLEAN NOT NULL DEFAULT 0,
                        task_status JSON,
                        artifact JSON,
                        deployment JSON,
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )

        try:
            await database.init_db()
            async with test_engine.begin() as conn:
                result = await conn.execute(text("PRAGMA table_info(messages)"))
                columns = {row[1] for row in result}
            assert "kind" in columns
            assert "meta" in columns
        finally:
            await test_engine.dispose()

    asyncio.run(run())


def test_serialize_includes_kind():
    message = ChatMessage(
        id=1,
        session_id=1,
        sender="AgentHub",
        avatar="A",
        content="PM note",
        kind="note",
        is_user=False,
    )

    data = serialize_message(message)

    assert data["kind"] == "note"


def test_serialize_includes_meta():
    message = ChatMessage(
        id=1,
        session_id=1,
        sender="AgentHub",
        avatar="A",
        content="PM summary",
        kind="note",
        meta={"kind": "pm_note", "subtype": "summary", "counts": {"ok": 1}},
        is_user=False,
    )

    data = serialize_message(message)

    assert data["meta"] == {"kind": "pm_note", "subtype": "summary", "counts": {"ok": 1}}


def test_serialize_includes_task_id():
    message = ChatMessage(
        id=1,
        session_id=1,
        sender="Qwen",
        avatar="Q",
        content="worker result",
        task_id="t2",
        is_user=False,
    )

    data = serialize_message(message)

    assert data["task_id"] == "t2"


def test_broadcast_note_persists(tmp_path):
    async def run():
        db_path = tmp_path / "broadcast.db"
        test_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
        session_factory = async_sessionmaker(bind=test_engine, expire_on_commit=False, autoflush=False)

        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        manager = _Manager()
        dispatcher = AgentDispatcher(manager=manager)
        try:
            async with session_factory() as db_session:
                session = ChatSession(name="Group", type="group", agents=["Orchestrator", "Qwen"])
                db_session.add(session)
                await db_session.flush()

                message = await dispatcher.broadcast_note(
                    session,
                    db_session,
                    "PM decided",
                    subtype="decision",
                    meta={"task_id": "t1", "assignee": "Qwen"},
                )
                await db_session.flush()

                result = await db_session.execute(select(ChatMessage).where(ChatMessage.id == message.id))
                persisted = result.scalar_one()

                assert persisted.kind == "note"
                assert persisted.meta == {
                    "kind": "pm_note",
                    "subtype": "decision",
                    "task_id": "t1",
                    "assignee": "Qwen",
                }
                assert manager.payloads[-1][0] == session.id
                assert manager.payloads[-1][1]["kind"] == "note"
                assert manager.payloads[-1][1]["content"] == "PM decided"
                assert manager.payloads[-1][1]["meta"] == persisted.meta
        finally:
            await test_engine.dispose()

    asyncio.run(run())

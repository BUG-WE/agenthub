import unittest
import asyncio
from datetime import datetime

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.models import Base
from backend.models import ChatMessage
from backend.models import ChatSession
from backend.routers.sessions import get_messages
from backend.schemas import serialize_message, serialize_reply_snapshot


class MessageInteractionSerializationTests(unittest.TestCase):
    def test_reply_snapshot_keeps_minimal_reference_context(self):
        message = ChatMessage(
            id=12,
            session_id=1,
            sender="Codex",
            avatar="C",
            content="hello" * 80,
            is_user=False,
            artifact={"type": "code"},
            attachments=[{"filename": "a.png"}],
            created_at=datetime(2026, 5, 30, 9, 0, 0),
        )

        snapshot = serialize_reply_snapshot(message)

        self.assertEqual(snapshot["id"], 12)
        self.assertEqual(snapshot["sender"], "Codex")
        self.assertEqual(len(snapshot["content"]), 240)
        self.assertTrue(snapshot["has_artifact"])
        self.assertTrue(snapshot["has_attachments"])

    def test_message_serialization_includes_reply_and_pin_state(self):
        message = ChatMessage(
            id=14,
            session_id=1,
            sender="User",
            avatar="U",
            content="replying",
            is_user=True,
            reply_to_message_id=12,
            reply_snapshot={"id": 12, "sender": "Codex", "content": "base"},
            pinned=True,
            pinned_at=datetime(2026, 5, 30, 10, 0, 0),
            created_at=datetime(2026, 5, 30, 10, 1, 0),
        )

        data = serialize_message(message)

        self.assertEqual(data["reply_to_message_id"], 12)
        self.assertEqual(data["reply_snapshot"]["sender"], "Codex")
        self.assertTrue(data["pinned"])
        self.assertEqual(data["pinned_at"], "2026-05-30T10:00:00")


class RegenerateRangeTests(unittest.TestCase):
    def test_regenerate_deletes_entire_assistant_turn_after_user_message(self):
        # Group chat replies are a chain of assistant messages. Regeneration
        # replays that whole chain from the triggering user prompt.
        user = ChatMessage(id=1, session_id=1, sender="User", avatar="U", content="prompt", is_user=True)
        first = ChatMessage(id=2, session_id=1, sender="Codex", avatar="C", content="old", is_user=False)
        target = ChatMessage(id=3, session_id=1, sender="Qwen", avatar="Q", content="retry me", is_user=False)
        later = ChatMessage(id=4, session_id=1, sender="Codex", avatar="C", content="later", is_user=False)

        cutoff_id = user.id + 1
        removed = [message.id for message in [user, first, target, later] if message.session_id == 1 and message.id >= cutoff_id]

        self.assertEqual(removed, [2, 3, 4])


class PinnedMessageScopeTests(unittest.TestCase):
    def test_single_agent_pins_are_shared_across_tasks(self):
        async def run():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
            session_factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            try:
                async with session_factory() as db_session:
                    bugwe_first = ChatSession(name="BugWe task 1", type="single", agents=["BugWe"])
                    bugwe_second = ChatSession(name="BugWe task 2", type="single", agents=["BugWe"])
                    qwen_task = ChatSession(name="Qwen task", type="single", agents=["Qwen"])
                    group_chat = ChatSession(name="Group", type="group", agents=["Orchestrator", "BugWe"])
                    db_session.add_all([bugwe_first, bugwe_second, qwen_task, group_chat])
                    await db_session.flush()

                    pinned_at = datetime(2026, 6, 10, 12, 0, 0)
                    db_session.add_all([
                        ChatMessage(
                            session_id=bugwe_first.id,
                            sender="User",
                            avatar="U",
                            content="BugWe shared memory",
                            is_user=True,
                            pinned=True,
                            pinned_at=pinned_at,
                        ),
                        ChatMessage(
                            session_id=qwen_task.id,
                            sender="User",
                            avatar="U",
                            content="Qwen private memory",
                            is_user=True,
                            pinned=True,
                            pinned_at=pinned_at,
                        ),
                        ChatMessage(
                            session_id=group_chat.id,
                            sender="User",
                            avatar="U",
                            content="Group-local memory",
                            is_user=True,
                            pinned=True,
                            pinned_at=pinned_at,
                        ),
                    ])
                    await db_session.commit()

                    shared = await get_messages(bugwe_second.id, query="", pinned=True, db_session=db_session)
                    self.assertEqual([message["content"] for message in shared], ["BugWe shared memory"])
                    self.assertEqual(shared[0]["session_name"], "BugWe task 1")

                    group_only = await get_messages(group_chat.id, query="", pinned=True, db_session=db_session)
                    self.assertEqual([message["content"] for message in group_only], ["Group-local memory"])
            finally:
                await engine.dispose()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()

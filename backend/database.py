from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .models import Base

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "agenthub.db"
DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH.as_posix()}"

engine: AsyncEngine = create_async_engine(
    DATABASE_URL,
    echo=False,
    future=True,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if engine.url.get_backend_name().startswith("sqlite"):
            existing = await conn.execute(text("PRAGMA table_info(sessions)"))
            columns = {row[1] for row in existing}
            if "status" not in columns:
                await conn.execute(text("ALTER TABLE sessions ADD COLUMN status VARCHAR(32) NOT NULL DEFAULT 'active'"))
            if "archived_at" not in columns:
                await conn.execute(text("ALTER TABLE sessions ADD COLUMN archived_at DATETIME"))
            if "pinned" not in columns:
                await conn.execute(text("ALTER TABLE sessions ADD COLUMN pinned BOOLEAN NOT NULL DEFAULT 0"))
            existing_custom = await conn.execute(text("PRAGMA table_info(custom_agents)"))
            custom_columns = {row[1] for row in existing_custom}
            if "tags" not in custom_columns:
                await conn.execute(text("ALTER TABLE custom_agents ADD COLUMN tags JSON NOT NULL DEFAULT '[]'"))
            if custom_columns and "command_path" not in custom_columns:
                await conn.execute(text("ALTER TABLE custom_agents ADD COLUMN command_path VARCHAR(500) NOT NULL DEFAULT ''"))
            if custom_columns and "working_dir" not in custom_columns:
                await conn.execute(text("ALTER TABLE custom_agents ADD COLUMN working_dir VARCHAR(1000) NOT NULL DEFAULT ''"))
            if custom_columns and "tool_names" not in custom_columns:
                await conn.execute(text("ALTER TABLE custom_agents ADD COLUMN tool_names JSON"))
            existing_settings = await conn.execute(text("PRAGMA table_info(app_settings)"))
            settings_columns = {row[1] for row in existing_settings}
            if settings_columns and "updated_at" not in settings_columns:
                await conn.execute(text("ALTER TABLE app_settings ADD COLUMN updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP"))
            existing_messages = await conn.execute(text("PRAGMA table_info(messages)"))
            message_columns = {row[1] for row in existing_messages}
            if message_columns and "kind" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN kind VARCHAR(32) NOT NULL DEFAULT 'message'"))
            if message_columns and "task_id" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN task_id VARCHAR(64)"))
            if message_columns and "attachments" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN attachments JSON"))
            if message_columns and "reasoning" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN reasoning TEXT"))
            if message_columns and "reply_to_message_id" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN reply_to_message_id INTEGER"))
            if message_columns and "reply_snapshot" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN reply_snapshot JSON"))
            if message_columns and "pinned" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN pinned BOOLEAN NOT NULL DEFAULT 0"))
            if message_columns and "pinned_at" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN pinned_at DATETIME"))
            if message_columns and "meta" not in message_columns:
                await conn.execute(text("ALTER TABLE messages ADD COLUMN meta JSON"))
            existing_tool_calls = await conn.execute(text("PRAGMA table_info(tool_calls)"))
            tool_call_columns = {row[1] for row in existing_tool_calls}
            if tool_call_columns:
                if "task_id" not in tool_call_columns:
                    await conn.execute(text("ALTER TABLE tool_calls ADD COLUMN task_id VARCHAR(64)"))
                if "completed_at" not in tool_call_columns:
                    await conn.execute(text("ALTER TABLE tool_calls ADD COLUMN completed_at DATETIME"))


async def close_db() -> None:
    await engine.dispose()


async def get_db_session() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.openai_adapter import build_mock_response, call_llm_stream
from ..models import ChatMessage, ChatSession
from ..schemas import avatar_for_sender, serialize_message


class BroadcastManager(Protocol):
    async def broadcast_session(self, session_id: int, payload: dict[str, Any]) -> None: ...


@dataclass(slots=True)
class _StreamState:
    content: str = ""
    task_status: dict[str, Any] | None = None
    artifact: dict[str, Any] | None = None
    deployment: dict[str, Any] | None = None


class AgentDispatcher:
    def __init__(self, manager: BroadcastManager | None = None) -> None:
        self._manager = manager

    async def handle_message(self, session_id: int, content: str, db_session: AsyncSession) -> None:
        session = await self._get_session(db_session, session_id)
        if session is None:
            raise LookupError(f"Session {session_id} was not found")

        user_content = content.strip()
        if not user_content:
            raise ValueError("content cannot be empty")

        await self._touch_session(session, user_content)
        await db_session.flush()

        is_group = self._is_group_session(session, user_content)
        history = await self._load_session_messages(db_session, session_id)

        if is_group:
            await self._run_group_flow(session, history, user_content, db_session)
        else:
            agents = list(session.agents or []) or ["Claude Code"]
            await self._run_single_flow(session, history, user_content, agents[0], db_session)

        await db_session.commit()

    async def _run_single_flow(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        model_name: str,
        db_session: AsyncSession,
    ) -> None:
        await self._stream_agent_reply(
            session=session,
            model_name=model_name,
            history=history,
            user_content=user_content,
            db_session=db_session,
        )

    async def _run_group_flow(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> None:
        prompt_history = self._build_prompt_messages(history, user_content)

        orchestrator = await self._stream_agent_reply(
            session=session,
            model_name="Orchestrator",
            history=prompt_history,
            user_content=user_content,
            db_session=db_session,
        )
        prompt_history = [*prompt_history, {"role": "assistant", "content": orchestrator.content, "sender": "Orchestrator"}]

        claude = await self._stream_agent_reply(
            session=session,
            model_name="Claude Code",
            history=prompt_history,
            user_content=user_content,
            db_session=db_session,
        )
        prompt_history = [*prompt_history, {"role": "assistant", "content": claude.content, "sender": "Claude Code"}]

        await self._stream_agent_reply(
            session=session,
            model_name="Codex",
            history=prompt_history,
            user_content=user_content,
            db_session=db_session,
        )

    async def _stream_agent_reply(
        self,
        session: ChatSession,
        model_name: str,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> _StreamState:
        prompt_messages = self._build_prompt_messages(history, user_content)
        bundle = build_mock_response(prompt_messages, model_name)
        state = _StreamState()

        message = ChatMessage(
            session_id=session.id,
            sender=model_name,
            avatar=avatar_for_sender(model_name),
            content="",
            is_user=False,
            task_status=bundle.get("task_status"),
            artifact=bundle.get("artifact"),
            deployment=bundle.get("deployment"),
        )
        db_session.add(message)
        await db_session.flush()
        await self._broadcast(db_session, session.id, serialize_message(message))

        async for chunk in call_llm_stream(prompt_messages, model_name):
            state.content += chunk
            message.content = state.content
            await db_session.flush()
            await self._broadcast(db_session, session.id, serialize_message(message))

        final_payload = build_mock_response(prompt_messages, model_name)
        message.content = state.content or final_payload["text"]
        message.task_status = final_payload.get("task_status")
        message.artifact = final_payload.get("artifact")
        message.deployment = final_payload.get("deployment")

        await self._touch_session(session, message.content)
        await db_session.flush()
        await self._broadcast(db_session, session.id, serialize_message(message))

        state.content = message.content
        state.task_status = message.task_status
        state.artifact = message.artifact
        state.deployment = message.deployment
        return state

    async def _broadcast(self, db_session: AsyncSession, session_id: int, payload: dict[str, Any]) -> None:
        if self._manager is None:
            return
        await self._manager.broadcast_session(session_id, payload)

    async def _get_session(self, db_session: AsyncSession, session_id: int) -> ChatSession | None:
        return await db_session.get(ChatSession, session_id)

    async def _load_session_messages(self, db_session: AsyncSession, session_id: int) -> list[dict[str, Any]]:
        stmt = select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        result = await db_session.execute(stmt)
        return [
            {
                "role": "user" if message.is_user else "assistant",
                "content": message.content,
                "sender": message.sender,
            }
            for message in result.scalars().all()
        ]

    def _build_prompt_messages(self, history: list[dict[str, Any]], user_content: str) -> list[dict[str, Any]]:
        normalized = user_content.strip()
        for message in reversed(history):
            if message.get("role") == "user" and str(message.get("content", "")).strip() == normalized:
                return history
        return [*history, {"role": "user", "content": normalized, "sender": "User"}]

    async def _touch_session(self, session: ChatSession, preview: str) -> None:
        session.preview = preview[:160]
        session.last_active_at = datetime.utcnow()

    def _is_group_session(self, session: ChatSession, content: str) -> bool:
        if session.type == "group":
            return True
        return "@" in content

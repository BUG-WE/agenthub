from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.openai_adapter import call_llm_stream
from ..agents.registry import agent_meta_from_custom, get_agent, list_group_agents
from ..models import ChatMessage, ChatSession, CustomAgent
from ..schemas import avatar_for_sender, serialize_message
from .artifacts import ARTIFACT_SYSTEM_PROMPT, content_with_artifact_context, parse_agent_output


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

        # Content may be empty when the user only attached files/images. In
        # that case the most recent persisted user message still carries the
        # attachments, so dispatch can proceed without text.
        user_content = content.strip()
        if not user_content:
            latest = await self._latest_user_message(db_session, session_id)
            if latest is None or not (latest.attachments or latest.content):
                raise ValueError("content or attachments required")

        await self._touch_session(session, user_content or session.preview or "(attachment)")
        if getattr(session, "status", "active") == "archived":
            session.status = "active"
            session.archived_at = None
        await db_session.flush()

        is_group = self._is_group_session(session, user_content)
        history = await self._load_session_messages(db_session, session_id)

        if is_group:
            await self._run_group_flow(session, history, user_content, db_session)
        else:
            agents = list(session.agents or []) or ["BugWe"]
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
        prompt_history = [
            *prompt_history,
            {
                "role": "assistant",
                "content": content_with_artifact_context(orchestrator.content, orchestrator.artifact, orchestrator.deployment),
                "sender": "Orchestrator",
            },
        ]

        # Chain through all group-enabled agents from the registry
        for agent_meta in list_group_agents():
            reply = await self._stream_agent_reply(
                session=session,
                model_name=agent_meta.name,
                history=prompt_history,
                user_content=user_content,
                db_session=db_session,
            )
            prompt_history = [
                *prompt_history,
                {
                    "role": "assistant",
                    "content": content_with_artifact_context(reply.content, reply.artifact, reply.deployment),
                    "sender": agent_meta.name,
                },
            ]

    async def _stream_agent_reply(
        self,
        session: ChatSession,
        model_name: str,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> _StreamState:
        prompt_messages = self._build_prompt_messages(history, user_content)
        state = _StreamState()
        agent_meta = await self._resolve_agent(db_session, model_name)

        message = ChatMessage(
            session_id=session.id,
            sender=model_name,
            avatar=agent_meta.avatar if agent_meta else avatar_for_sender(model_name),
            content="",
            is_user=False,
            task_status=None,
            artifact=None,
            deployment=None,
        )
        db_session.add(message)
        await db_session.flush()
        await self._broadcast(db_session, session.id, serialize_message(message))

        async for chunk in call_llm_stream(prompt_messages, model_name, agent_override=agent_meta):
            state.content += chunk
            message.content = state.content
            await db_session.flush()
            await self._broadcast(db_session, session.id, serialize_message(message))

        parsed = parse_agent_output(state.content)
        message.content = parsed.content
        message.artifact = parsed.artifact
        message.deployment = parsed.deployment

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

    async def _resolve_agent(self, db_session: AsyncSession, name: str):
        builtin = get_agent(name)
        if builtin is not None:
            return builtin

        stmt = select(CustomAgent).where(CustomAgent.name == name, CustomAgent.enabled.is_(True))
        result = await db_session.execute(stmt)
        custom = result.scalar_one_or_none()
        return agent_meta_from_custom(custom) if custom is not None else None

    async def _latest_user_message(self, db_session: AsyncSession, session_id: int) -> ChatMessage | None:
        stmt = (
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id, ChatMessage.is_user.is_(True))
            .order_by(ChatMessage.id.desc())
            .limit(1)
        )
        result = await db_session.execute(stmt)
        return result.scalar_one_or_none()

    async def _load_session_messages(self, db_session: AsyncSession, session_id: int) -> list[dict[str, Any]]:
        stmt = select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        result = await db_session.execute(stmt)
        return [
            {
                "role": "user" if message.is_user else "assistant",
                "content": content_with_artifact_context(message.content, message.artifact, message.deployment),
                "sender": message.sender,
                # Image/file descriptors flow through history so vision-capable
                # adapters can turn them into multimodal content blocks.
                "attachments": message.attachments or [],
            }
            for message in result.scalars().all()
        ]

    def _build_prompt_messages(self, history: list[dict[str, Any]], user_content: str) -> list[dict[str, Any]]:
        history = self._with_system_context(history)
        normalized = user_content.strip()
        for message in reversed(history):
            if message.get("role") == "user" and str(message.get("content", "")).strip() == normalized:
                return history
        return [*history, {"role": "user", "content": normalized, "sender": "User"}]

    def _with_system_context(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if any(message.get("sender") == "AgentHub" and message.get("role") == "system" for message in history):
            return history
        return [{"role": "system", "content": ARTIFACT_SYSTEM_PROMPT, "sender": "AgentHub"}, *history]

    async def _touch_session(self, session: ChatSession, preview: str) -> None:
        session.preview = preview[:160]
        session.last_active_at = datetime.utcnow()

    def _is_group_session(self, session: ChatSession, content: str) -> bool:
        if session.type == "group":
            return True
        return "@" in content

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.openai_adapter import call_llm_stream
from ..agents.registry import agent_meta_from_custom, get_agent, list_group_agents
from ..models import ChatMessage, ChatSession, CustomAgent
from ..schemas import avatar_for_sender, serialize_message
from .artifacts import ARTIFACT_SYSTEM_PROMPT, content_with_artifact_context, extract_thinking, parse_agent_output, stream_agent_output


class BroadcastManager(Protocol):
    async def broadcast_session(self, session_id: int, payload: dict[str, Any]) -> None: ...


# Prefixes that strongly signal the model is in "implicit thinking" mode
# (template pre-emitted `<think>`). When we see them at the start of a stream
# we route every chunk into reasoning until `</think>` actually arrives.
_IMPLICIT_THINKING_PREFIXES: tuple[str, ...] = (
    "thinking process",
    "<think>",
    "let me think",
    "let me analyze",
    "let me first",
    "first, let me",
    "first, i",
    "first i need",
    "analysis:",
    "analyzing",
    "好的，让我",
    "让我分析",
    "让我先",
    "首先，",
    "思考：",
    "思考过程",
)

_MENTION_ALL_ALIASES = {"all", "ALL", "All", "全员", "所有人", "大家"}


def _looks_like_implicit_thinking(buffer: str) -> bool:
    """Decide once at the start of a stream whether to treat all unmarked
    text as in-progress reasoning. Returning True hides the body until a
    `</think>` arrives; False keeps the original behaviour (show as content).
    """
    if "</think>" in buffer:
        return True
    stripped = buffer.lstrip().lower()
    return any(stripped.startswith(prefix) for prefix in _IMPLICIT_THINKING_PREFIXES)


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
        member_names = self._group_member_names(session)
        mentioned_members = self._mentioned_member_names(user_content, ["Orchestrator", *member_names])

        if mentioned_members:
            for member_name in mentioned_members:
                agent_meta = await self._resolve_agent(db_session, member_name)
                if agent_meta is None:
                    continue
                reply = await self._stream_agent_reply(
                    session=session,
                    model_name=member_name,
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
            return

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

        # Chain through the members currently configured on this group.
        member_names = member_names or [agent_meta.name for agent_meta in list_group_agents()]
        for member_name in member_names:
            agent_meta = await self._resolve_agent(db_session, member_name)
            if agent_meta is None:
                continue
            reply = await self._stream_agent_reply(
                session=session,
                model_name=member_name,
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
            reasoning=None,
        )
        db_session.add(message)
        await db_session.flush()
        await self._broadcast(db_session, session.id, serialize_message(message))

        # Accumulate raw text (including any <think>…</think> tags) and split
        # it on every chunk so the broadcast only carries the user-visible part
        # in `content` while reasoning streams into its own field.
        #
        # `implicit_mode` handles the Qwen3 / R1 case where the chat template
        # pre-emits <think> on the server side and the model only outputs the
        # closing tag. Without this, the user would see thinking content
        # briefly flash in the main bubble before snapping into the panel
        # when </think> finally arrives. We decide once on the early prefix.
        raw_buffer = ""
        implicit_mode: bool | None = None
        async for chunk in call_llm_stream(prompt_messages, model_name, agent_override=agent_meta):
            raw_buffer += chunk

            if implicit_mode is None and len(raw_buffer) >= 24:
                implicit_mode = _looks_like_implicit_thinking(raw_buffer)

            if implicit_mode and "</think>" not in raw_buffer and "<think>" not in raw_buffer:
                # Pure mid-stream reasoning: route everything to the panel.
                message.content = ""
                message.reasoning = raw_buffer
                message.task_status = None
            else:
                reasoning, visible, _ = extract_thinking(raw_buffer)
                streamed = stream_agent_output(visible)
                message.content = streamed.content
                message.task_status = streamed.task_status
                message.reasoning = reasoning or None

            state.content = raw_buffer  # full raw kept for final parse
            await db_session.flush()
            await self._broadcast(db_session, session.id, serialize_message(message))

        parsed = parse_agent_output(raw_buffer)
        message.content = parsed.content
        message.task_status = None
        message.artifact = parsed.artifact
        message.deployment = parsed.deployment
        message.reasoning = parsed.reasoning or None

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

    def _group_member_names(self, session: ChatSession) -> list[str]:
        return [
            name
            for name in list(session.agents or [])
            if name and name != "Orchestrator"
        ]

    def _mentioned_member_names(self, content: str, candidate_names: list[str]) -> list[str]:
        if "@" not in content:
            return []

        names = []
        for name in candidate_names:
            clean = str(name).strip()
            if clean and clean not in names:
                names.append(clean)

        ordered_names = sorted(names, key=len, reverse=True)
        mentioned: list[str] = []
        lower_content = content.lower()
        if any(f"@{alias.lower()}" in lower_content for alias in _MENTION_ALL_ALIASES):
            return []

        for match in re.finditer("@", content):
            start = match.end()
            for name in ordered_names:
                if not content.startswith(name, start):
                    continue
                end = start + len(name)
                if not self._is_mention_boundary(content, end):
                    continue
                if name not in mentioned:
                    mentioned.append(name)
                break
        return mentioned

    def _is_mention_boundary(self, content: str, index: int) -> bool:
        if index >= len(content):
            return True
        char = content[index]
        if char.isspace():
            return True
        if char in "，。！？、,.!?:：;；)]}）】":
            return True
        # Let Chinese prose continue immediately after an @ token, e.g. @BugWe请看.
        return "\u4e00" <= char <= "\u9fff"

    def _is_group_session(self, session: ChatSession, content: str) -> bool:
        if session.type == "group":
            return True
        return "@" in content

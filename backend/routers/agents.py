"""REST endpoint: list available agents (for the @mention picker)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.openai_adapter import describe_cli_provider, test_agent_connection as run_agent_connection_test
from ..adapters.openai_adapter import test_agent_connection_config
from ..agents.registry import (
    LEGACY_V1_FULL_TOOLSET,
    AgentMeta,
    agent_meta_from_custom,
    default_agenthub_tools_for_provider,
    list_agents,
)
from ..database import get_db_session
from ..models import AppSetting, ChatMessage, ChatSession, CustomAgent
from ..services.tools import build_default_registry
from ..services.settings import get_runtime_cli_commands, save_runtime_cli_commands
from ..schemas import AgentConnectionTestRequest, AgentCreateRequest, AgentUpdateRequest, serialize_agent

router = APIRouter()

AGENT_OVERRIDES_KEY = "agent_overrides"


def _clean_tags(tags: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    for tag in tags or []:
        value = str(tag).strip()
        if value and value not in cleaned:
            cleaned.append(value[:32])
    return cleaned[:8]


def _clean_tool_names(tool_names: list[str] | None) -> list[str] | None:
    if tool_names is None:
        return None
    registry = build_default_registry()
    known = set(registry.tool_names())
    cleaned: list[str] = []
    unknown: list[str] = []
    for item in tool_names:
        raw = str(item or "").strip()
        if not raw:
            continue
        name = registry.resolve_name(raw)
        if name not in known:
            unknown.append(raw)
            continue
        if name not in cleaned:
            cleaned.append(name)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown tools: {', '.join(unknown)}",
        )
    return cleaned


def _normalize_saved_tool_names(provider: str, cleaned: list[str] | None) -> list[str] | None:
    """Store a full selection as None ("all tools") so tools registered later
    are included automatically. CLI providers keep explicit lists because for
    them None means the restricted provider defaults, not "all"."""
    if cleaned is None:
        return None
    if default_agenthub_tools_for_provider(provider) is not None:
        return cleaned
    if set(cleaned) >= set(build_default_registry().tool_names()):
        return None
    return cleaned


def _initial_tool_names_for_agent(provider: str, tool_names: list[str] | None) -> list[str] | None:
    if tool_names is not None:
        return _normalize_saved_tool_names(provider, _clean_tool_names(tool_names))
    default_names = default_agenthub_tools_for_provider(provider)
    return _clean_tool_names(default_names) if default_names is not None else None


async def _load_agent_overrides(db_session: AsyncSession) -> dict[str, dict[str, Any]]:
    setting = await db_session.get(AppSetting, AGENT_OVERRIDES_KEY)
    value = dict(getattr(setting, "value", None) or {})
    overrides = {str(key): dict(item or {}) for key, item in value.items()}
    builtin_providers = {item.name: item.provider for item in list_agents(enabled_only=False)}
    for name, override in overrides.items():
        tool_names = override.get("tool_names")
        if (
            isinstance(tool_names, list)
            and set(tool_names) >= LEGACY_V1_FULL_TOOLSET
            and default_agenthub_tools_for_provider(builtin_providers.get(name, "")) is None
        ):
            # Pre-artifact.edit "select all" snapshot: restore the original
            # "all tools" intent so newer tools are not silently excluded.
            override["tool_names"] = None
    return overrides


async def _save_agent_overrides(db_session: AsyncSession, overrides: dict[str, dict[str, Any]]) -> None:
    setting = await db_session.get(AppSetting, AGENT_OVERRIDES_KEY)
    if setting is None:
        setting = AppSetting(key=AGENT_OVERRIDES_KEY, value={})
        db_session.add(setting)
    setting.value = overrides
    setting.updated_at = datetime.utcnow()
    await db_session.commit()


def _apply_agent_override(agent: AgentMeta, override: dict[str, Any] | None) -> AgentMeta:
    if not override:
        return agent
    updates: dict[str, Any] = {}
    if "avatar" in override:
        updates["avatar"] = str(override.get("avatar") or agent.avatar)
    if "description" in override:
        updates["description"] = str(override.get("description") or "")
    if "tags" in override:
        updates["tags"] = _clean_tags(list(override.get("tags") or []))
    if "model" in override:
        updates["model"] = str(override.get("model") or "")
    if "command_path" in override:
        updates["command_path"] = str(override.get("command_path") or "")
    if "working_dir" in override:
        updates["working_dir"] = str(override.get("working_dir") or "")
    if "system_prompt" in override:
        updates["system_prompt"] = str(override.get("system_prompt") or "")
    if "tool_names" in override:
        value = override.get("tool_names")
        updates["tool_names"] = (
            list(value or [])
            if value is not None
            else default_agenthub_tools_for_provider(agent.provider)
        )
    return replace(agent, **updates)


def _estimate_tokens(*parts: str | None) -> int:
    text = "".join(part or "" for part in parts)
    if not text:
        return 0
    ascii_chars = sum(1 for char in text if ord(char) < 128)
    non_ascii_chars = len(text) - ascii_chars
    return max(1, round(ascii_chars / 4 + non_ascii_chars * 0.75))


def _work_minutes_for_session(messages: list[ChatMessage]) -> int:
    if len(messages) < 2:
        return 0

    total = 0.0
    for previous, current in zip(messages, messages[1:]):
        gap = (current.created_at - previous.created_at).total_seconds() / 60
        if 0 < gap <= 30:
            total += gap
    return round(total)


@router.get("/agents")
async def get_agents(db_session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    """Return all enabled agents with metadata for the @mention UI."""
    overrides = await _load_agent_overrides(db_session)
    builtin_agents = [
        _apply_agent_override(agent, overrides.get(agent.name))
        for agent in list_agents()
        if not overrides.get(agent.name, {}).get("hidden")
    ]
    stmt = select(CustomAgent).where(CustomAgent.enabled.is_(True)).order_by(CustomAgent.created_at.asc(), CustomAgent.id.asc())
    result = await db_session.execute(stmt)
    custom_agents = [agent_meta_from_custom(agent) for agent in result.scalars().all()]
    return [serialize_agent(agent) for agent in [*builtin_agents, *custom_agents]]


@router.get("/agents/{agent_name}/dashboard")
async def get_agent_dashboard(
    agent_name: str,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Aggregate lightweight usage stats for one contact.

    The app does not receive provider usage payloads yet, so token counts are
    clearly reported as estimates based on message text and reasoning length.
    """
    now = datetime.utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    session_result = await db_session.execute(
        select(ChatSession).order_by(ChatSession.last_active_at.desc(), ChatSession.created_at.desc())
    )
    sessions = [
        session
        for session in session_result.scalars().all()
        if agent_name in (session.agents or [])
    ]
    session_ids = [session.id for session in sessions]

    messages_by_session: dict[int, list[ChatMessage]] = {session.id: [] for session in sessions}
    if session_ids:
        message_result = await db_session.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id.in_(session_ids))
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        )
        for message in message_result.scalars().all():
            messages_by_session.setdefault(message.session_id, []).append(message)

    active_sessions = [session for session in sessions if session.status != "archived"]
    archived_sessions = [session for session in sessions if session.status == "archived"]
    today_sessions = [session for session in sessions if session.last_active_at >= today_start]
    today_messages = [
        message
        for messages in messages_by_session.values()
        for message in messages
        if message.created_at >= today_start
    ]
    assistant_messages = [
        message
        for messages in messages_by_session.values()
        for message in messages
        if not message.is_user and message.sender == agent_name
    ]
    running_sessions = [
        session
        for session in active_sessions
        if messages_by_session.get(session.id)
        and not messages_by_session[session.id][-1].is_user
        and not (messages_by_session[session.id][-1].content or "").strip()
    ]

    estimated_total_tokens = sum(
        _estimate_tokens(message.content, message.reasoning)
        for messages in messages_by_session.values()
        for message in messages
    )
    estimated_today_tokens = sum(
        _estimate_tokens(message.content, message.reasoning)
        for message in today_messages
    )
    today_work_minutes = sum(
        _work_minutes_for_session([message for message in messages if message.created_at >= today_start])
        for messages in messages_by_session.values()
    )
    total_work_minutes = sum(_work_minutes_for_session(messages) for messages in messages_by_session.values())

    def task_summary(session: ChatSession) -> dict[str, Any]:
        messages = messages_by_session.get(session.id, [])
        last_message = messages[-1] if messages else None
        return {
            "id": session.id,
            "title": session.name,
            "status": session.status,
            "pinned": bool(session.pinned),
            "preview": session.preview,
            "last_active_at": session.last_active_at.isoformat(),
            "message_count": len(messages),
            "estimated_tokens": sum(_estimate_tokens(message.content, message.reasoning) for message in messages),
            "last_sender": last_message.sender if last_message else "",
        }

    recent_tasks = [task_summary(session) for session in sessions[:8]]
    running_tasks = [task_summary(session) for session in running_sessions[:3]]

    return {
        "agent": agent_name,
        "generated_at": now.isoformat(),
        "active_task_count": len(active_sessions),
        "completed_task_count": len(archived_sessions),
        "total_task_count": len(sessions),
        "today_task_count": len(today_sessions),
        "running_task_count": len(running_sessions),
        "assistant_message_count": len(assistant_messages),
        "message_count": sum(len(messages) for messages in messages_by_session.values()),
        "estimated_total_tokens": estimated_total_tokens,
        "estimated_today_tokens": estimated_today_tokens,
        "today_work_minutes": today_work_minutes,
        "total_work_minutes": total_work_minutes,
        "recent_tasks": recent_tasks,
        "running_tasks": running_tasks,
        "token_source": "estimated",
    }


@router.get("/agents/runtime-config")
async def get_runtime_config(db_session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await get_runtime_cli_commands(db_session)


@router.post("/agents/test")
async def test_agent_connection(data: AgentConnectionTestRequest) -> dict[str, Any]:
    """Test an Agent API config without saving it."""
    ok, message = await test_agent_connection_config(
        provider=data.provider,
        api_base=data.api_base,
        api_key=data.api_key,
        model=data.model,
    )
    return {"ok": ok, "message": message}


@router.get("/agents/cli-info/{provider}")
async def get_cli_info(provider: str) -> dict[str, Any]:
    """Return CLI detection status for a provider (claude_code / codex_cli / gemini_cli)."""
    if provider not in ("claude_code", "codex_cli", "gemini_cli"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid CLI provider")
    return describe_cli_provider(provider)


@router.patch("/agents/runtime-config")
async def update_runtime_config(
    data: dict[str, Any],
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return await save_runtime_cli_commands(
        db_session,
        claude_code_command=data.get("claudeCodeCommand"),
        codex_command=data.get("codexCommand"),
        gemini_command=data.get("geminiCommand"),
    )


@router.post("/agents/{agent_name}/test")
async def test_saved_agent_connection(
    agent_name: str,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    custom = await db_session.scalar(select(CustomAgent).where(CustomAgent.name == agent_name, CustomAgent.enabled.is_(True)))
    if custom is None:
        builtin = next((agent for agent in list_agents(enabled_only=False) if agent.name == agent_name), None)
        if builtin is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
        ok, message = await run_agent_connection_test(builtin)
        return {"ok": ok, "message": message, "provider": builtin.provider}

    ok, message = await run_agent_connection_test(custom)
    return {"ok": ok, "message": message, "provider": custom.provider}


@router.post("/agents", status_code=status.HTTP_201_CREATED)
async def create_agent(
    data: AgentCreateRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Persist a user-created OpenAI-compatible Agent contact."""
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Agent name cannot be empty")
    if name in {agent.name for agent in list_agents(enabled_only=False)}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Agent name conflicts with a built-in agent")

    existing = await db_session.execute(select(CustomAgent).where(CustomAgent.name == name))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Agent name already exists")

    agent = CustomAgent(
        name=name,
        avatar=data.avatar.strip() or "🤖",
        description=data.description.strip() or f"{data.model} via custom API",
        tags=_clean_tags(data.tags),
        provider=data.provider,
        api_base=data.api_base.strip().rstrip("/"),
        api_key=data.api_key.strip(),
        model=data.model.strip(),
        command_path=data.command_path.strip(),
        working_dir=data.working_dir.strip(),
        system_prompt=data.system_prompt.strip(),
        tool_names=_initial_tool_names_for_agent(data.provider, data.tool_names),
        enabled=True,
        group_chain=False,
    )
    db_session.add(agent)
    await db_session.commit()
    await db_session.refresh(agent)
    return serialize_agent(agent_meta_from_custom(agent))


@router.patch("/agents/{agent_name}")
async def update_agent(
    agent_name: str,
    data: AgentUpdateRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    agent = await db_session.scalar(select(CustomAgent).where(CustomAgent.name == agent_name, CustomAgent.enabled.is_(True)))
    if agent is None:
        builtin = next((item for item in list_agents(enabled_only=False) if item.name == agent_name), None)
        if builtin is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

        overrides = await _load_agent_overrides(db_session)
        override = dict(overrides.get(agent_name) or {})
        if data.avatar is not None:
            override["avatar"] = data.avatar.strip() or builtin.avatar
        if data.description is not None:
            override["description"] = data.description.strip()
        if data.tags is not None:
            override["tags"] = _clean_tags(data.tags)
        if data.model is not None:
            override["model"] = data.model.strip()
        if data.command_path is not None:
            override["command_path"] = data.command_path.strip()
        if data.working_dir is not None:
            override["working_dir"] = data.working_dir.strip()
        if data.system_prompt is not None:
            override["system_prompt"] = data.system_prompt.strip()
        if "tool_names" in data.model_fields_set:
            override["tool_names"] = _normalize_saved_tool_names(builtin.provider, _clean_tool_names(data.tool_names))
        override["hidden"] = False
        overrides[agent_name] = override
        await _save_agent_overrides(db_session, overrides)
        return serialize_agent(_apply_agent_override(builtin, override))

    previous_name = agent.name
    previous_provider = agent.provider
    if data.name is not None:
        name = data.name.strip()
        if name in {item.name for item in list_agents(enabled_only=False)}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Agent name conflicts with a built-in agent")
        existing = await db_session.scalar(select(CustomAgent).where(CustomAgent.name == name, CustomAgent.id != agent.id))
        if existing is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Agent name already exists")
        agent.name = name

    if data.avatar is not None:
        agent.avatar = data.avatar.strip() or "🤖"
    if data.description is not None:
        agent.description = data.description.strip()
    if data.tags is not None:
        agent.tags = _clean_tags(data.tags)
    if data.provider is not None:
        agent.provider = data.provider
    if data.api_base is not None:
        agent.api_base = data.api_base.strip().rstrip("/")
    if data.api_key is not None:
        agent.api_key = data.api_key.strip()
    if data.model is not None:
        agent.model = data.model.strip()
    if data.command_path is not None:
        agent.command_path = data.command_path.strip()
    if data.working_dir is not None:
        agent.working_dir = data.working_dir.strip()
    if data.system_prompt is not None:
        agent.system_prompt = data.system_prompt.strip()
    if "tool_names" in data.model_fields_set:
        agent.tool_names = _normalize_saved_tool_names(agent.provider, _clean_tool_names(data.tool_names))
    elif data.provider is not None and data.provider != previous_provider:
        agent.tool_names = _initial_tool_names_for_agent(agent.provider, None)

    if previous_name != agent.name:
        session_result = await db_session.execute(select(ChatSession))
        for session in session_result.scalars().all():
            names = list(session.agents or [])
            if previous_name in names:
                session.agents = [agent.name if item == previous_name else item for item in names]

        message_result = await db_session.execute(select(ChatMessage).where(ChatMessage.sender == previous_name))
        for message in message_result.scalars().all():
            message.sender = agent.name

    await db_session.commit()
    await db_session.refresh(agent)
    return serialize_agent(agent_meta_from_custom(agent))


@router.delete("/agents/{agent_name}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_agent(
    agent_name: str,
    db_session: AsyncSession = Depends(get_db_session),
) -> Response:
    agent = await db_session.scalar(select(CustomAgent).where(CustomAgent.name == agent_name, CustomAgent.enabled.is_(True)))
    if agent is None:
        builtin = next((item for item in list_agents(enabled_only=False) if item.name == agent_name), None)
        if builtin is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
        overrides = await _load_agent_overrides(db_session)
        override = dict(overrides.get(agent_name) or {})
        override["hidden"] = True
        overrides[agent_name] = override
        await _save_agent_overrides(db_session, overrides)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    agent.enabled = False
    await db_session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

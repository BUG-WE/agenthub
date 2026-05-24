"""REST endpoint: list available agents (for the @mention picker)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.openai_adapter import describe_cli_provider, test_agent_connection as run_agent_connection_test
from ..adapters.openai_adapter import test_agent_connection_config
from ..agents.registry import agent_meta_from_custom, list_agents
from ..database import get_db_session
from ..models import CustomAgent
from ..services.settings import get_runtime_cli_commands, save_runtime_cli_commands
from ..schemas import AgentConnectionTestRequest, AgentCreateRequest, AgentUpdateRequest, serialize_agent

router = APIRouter()


def _clean_tags(tags: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    for tag in tags or []:
        value = str(tag).strip()
        if value and value not in cleaned:
            cleaned.append(value[:32])
    return cleaned[:8]


@router.get("/agents")
async def get_agents(db_session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    """Return all enabled agents with metadata for the @mention UI."""
    stmt = select(CustomAgent).where(CustomAgent.enabled.is_(True)).order_by(CustomAgent.created_at.asc(), CustomAgent.id.asc())
    result = await db_session.execute(stmt)
    custom_agents = [agent_meta_from_custom(agent) for agent in result.scalars().all()]
    return [serialize_agent(agent) for agent in [*list_agents(), *custom_agents]]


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
        system_prompt=data.system_prompt.strip(),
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Custom agent not found")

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
    if data.system_prompt is not None:
        agent.system_prompt = data.system_prompt.strip()

    await db_session.commit()
    await db_session.refresh(agent)
    return serialize_agent(agent_meta_from_custom(agent))

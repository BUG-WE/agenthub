"""REST endpoint: list available agents (for the @mention picker)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ..agents.registry import list_agents

router = APIRouter()


@router.get("/agents")
async def get_agents() -> list[dict[str, Any]]:
    """Return all enabled agents with metadata for the @mention UI."""
    return [
        {
            "name": a.name,
            "avatar": a.avatar,
            "description": a.description,
            "provider": a.provider,
            "groupChain": a.group_chain,
        }
        for a in list_agents()
    ]

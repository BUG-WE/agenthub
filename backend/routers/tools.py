from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import case, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..models import ToolCall
from ..services.tools import build_default_registry
from ..services.tools.builtin import _find_office_binary

router = APIRouter()


@router.get("/tools")
async def list_tools(db_session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    registry = build_default_registry()
    definitions = []
    for definition in registry.tools():
        definitions.append(
            {
                "name": definition.name,
                "description": definition.description,
                "permission": definition.permission.value,
                "timeout_seconds": definition.timeout_seconds,
                "parameters_schema": definition.parameters_schema,
                "enabled": True,
                "source": "built-in",
            }
        )

    stats_rows = await db_session.execute(
        select(
            ToolCall.tool_name,
            func.count(ToolCall.id),
            func.sum(case((ToolCall.status == "failed", 1), else_=0)),
            func.avg(ToolCall.duration_ms),
        ).group_by(ToolCall.tool_name)
    )
    stats = {
        row[0]: {
            "calls": int(row[1] or 0),
            "failures": int(row[2] or 0),
            "avg_duration_ms": round(float(row[3] or 0)),
        }
        for row in stats_rows.all()
    }

    recent_rows = await db_session.execute(
        select(ToolCall).order_by(desc(ToolCall.created_at)).limit(20)
    )
    recent = [
        {
            "id": call.id,
            "tool_name": call.tool_name,
            "agent": call.agent,
            "status": call.status,
            "duration_ms": call.duration_ms,
            "error": call.error,
            "summary": call.result_summary,
            "created_at": call.created_at.isoformat() if call.created_at else None,
        }
        for call in recent_rows.scalars().all()
    ]

    return {
        "tools": definitions,
        "stats": stats,
        "recent_calls": recent,
        "dependencies": _tool_dependencies(),
    }


def _tool_dependencies() -> list[dict[str, Any]]:
    office = _find_office_binary()
    pdftoppm = shutil.which("pdftoppm")
    return [
        _dependency("python-pptx", _python_import_available("pptx"), "presentation.create_pptx"),
        _dependency("python-docx", _python_import_available("docx"), "document.create_docx"),
        _dependency("LibreOffice", bool(office), "PPTX online preview", office),
        _dependency("pdftoppm", bool(pdftoppm), "PPTX online preview", pdftoppm),
        _dependency("BeautifulSoup", _python_import_available("bs4"), "webpage.generate_or_repair_html"),
        _dependency("nh3", _python_import_available("nh3"), "webpage.generate_or_repair_html"),
        _dependency("markdown-it-py", _python_import_available("markdown_it"), "document/presentation outlines"),
    ]


def _dependency(name: str, ok: bool, feature: str, path: str | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "ok": ok,
        "feature": feature,
        "path": str(Path(path)) if path else "",
    }


def _python_import_available(module: str) -> bool:
    try:
        __import__(module)
        return True
    except Exception:
        return False

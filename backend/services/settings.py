from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AppSetting

SETTINGS_KEY = "runtime_cli_commands"

_RUNTIME_CLI_COMMANDS: dict[str, str] = {
    "claudeCodeCommand": "",
    "codexCommand": "",
    "geminiCommand": "",
}


def get_runtime_cli_commands_snapshot() -> dict[str, str]:
    return dict(_RUNTIME_CLI_COMMANDS)


def get_runtime_cli_command(provider: str) -> str:
    if provider == "claude_code":
        return _RUNTIME_CLI_COMMANDS.get("claudeCodeCommand", "").strip()
    if provider == "codex_cli":
        return _RUNTIME_CLI_COMMANDS.get("codexCommand", "").strip()
    if provider == "gemini_cli":
        return _RUNTIME_CLI_COMMANDS.get("geminiCommand", "").strip()
    return ""


async def load_runtime_cli_commands(db_session: AsyncSession) -> dict[str, str]:
    setting = await db_session.get(AppSetting, SETTINGS_KEY)
    value = dict(getattr(setting, "value", None) or {})
    _RUNTIME_CLI_COMMANDS["claudeCodeCommand"] = str(value.get("claudeCodeCommand", "") or "").strip()
    _RUNTIME_CLI_COMMANDS["codexCommand"] = str(value.get("codexCommand", "") or "").strip()
    _RUNTIME_CLI_COMMANDS["geminiCommand"] = str(value.get("geminiCommand", "") or "").strip()
    return get_runtime_cli_commands_snapshot()


async def save_runtime_cli_commands(
    db_session: AsyncSession,
    *,
    claude_code_command: str | None = None,
    codex_command: str | None = None,
    gemini_command: str | None = None,
) -> dict[str, str]:
    setting = await db_session.get(AppSetting, SETTINGS_KEY)
    if setting is None:
        setting = AppSetting(key=SETTINGS_KEY, value={})
        db_session.add(setting)

    payload = dict(setting.value or {})
    if claude_code_command is not None:
        payload["claudeCodeCommand"] = claude_code_command.strip()
    if codex_command is not None:
        payload["codexCommand"] = codex_command.strip()
    if gemini_command is not None:
        payload["geminiCommand"] = gemini_command.strip()

    setting.value = payload
    setting.updated_at = datetime.utcnow()
    await db_session.commit()
    await db_session.refresh(setting)
    return await load_runtime_cli_commands(db_session)


async def get_runtime_cli_commands(db_session: AsyncSession) -> dict[str, Any]:
    setting = await db_session.get(AppSetting, SETTINGS_KEY)
    value = dict(getattr(setting, "value", None) or {})
    return {
        "claudeCodeCommand": value.get("claudeCodeCommand", ""),
        "codexCommand": value.get("codexCommand", ""),
        "geminiCommand": value.get("geminiCommand", ""),
        "updatedAt": getattr(setting, "updated_at", None).isoformat() if getattr(setting, "updated_at", None) else None,
    }

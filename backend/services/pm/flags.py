"""Feature flags for the PM scheduler."""

from __future__ import annotations

import os


def _env_bool(name: str, default: bool = False) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def use_pm_scheduler() -> bool:
    return _env_bool("AGENTHUB_USE_PM_SCHEDULER", default=True)


USE_PM_SCHEDULER = use_pm_scheduler()
MAX_ROUNDS = int(os.getenv("AGENTHUB_PM_MAX_ROUNDS", "3"))

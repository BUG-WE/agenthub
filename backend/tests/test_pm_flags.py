import importlib

from backend.services.pm import flags


def test_pm_scheduler_flag_defaults_true(monkeypatch):
    monkeypatch.delenv("AGENTHUB_USE_PM_SCHEDULER", raising=False)
    monkeypatch.delenv("AGENTHUB_PM_MAX_ROUNDS", raising=False)

    reloaded = importlib.reload(flags)

    assert reloaded.USE_PM_SCHEDULER is True
    assert reloaded.MAX_ROUNDS == 3


def test_pm_scheduler_flag_accepts_false_values(monkeypatch):
    monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "false")

    reloaded = importlib.reload(flags)

    assert reloaded.USE_PM_SCHEDULER is False


def test_pm_scheduler_flag_accepts_true_values(monkeypatch):
    monkeypatch.setenv("AGENTHUB_USE_PM_SCHEDULER", "yes")
    monkeypatch.setenv("AGENTHUB_PM_MAX_ROUNDS", "5")

    reloaded = importlib.reload(flags)

    assert reloaded.USE_PM_SCHEDULER is True
    assert reloaded.MAX_ROUNDS == 5

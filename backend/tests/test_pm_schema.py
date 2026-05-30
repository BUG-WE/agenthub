import pytest
from pydantic import ValidationError

from backend.services.pm.schema import Strategy, TaskPlan, Verdict


def _task(task_id: str = "t1", **overrides):
    payload = {
        "id": task_id,
        "title": "Draft answer",
        "assignee": "Qwen",
        "depends_on": [],
        "done_when": "Return a concise answer",
    }
    payload.update(overrides)
    return payload


def test_minimal_plan():
    plan = TaskPlan.model_validate(
        {
            "version": 1,
            "strategy": "single",
            "goal": "Answer the user",
            "tasks": [_task()],
        }
    )

    assert plan.strategy is Strategy.SINGLE
    assert plan.tasks[0].id == "t1"


def test_plan_multi_task():
    plan = TaskPlan.model_validate(
        {
            "version": 1,
            "strategy": "plan",
            "goal": "Ship a small feature",
            "tasks": [
                _task("t1", assignee="Claude"),
                _task("t2", assignee="BugWe", depends_on=["t1"]),
                _task("t3", assignee="Codex", depends_on=["t2"]),
            ],
        }
    )

    assert plan.strategy is Strategy.PLAN
    assert len(plan.tasks) == 3


def test_reject_bad_task_id():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate(
            {
                "version": 1,
                "strategy": "single",
                "goal": "Answer the user",
                "tasks": [_task("x1")],
            }
        )


def test_reject_too_many_tasks():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate(
            {
                "version": 1,
                "strategy": "plan",
                "goal": "Too much work",
                "tasks": [_task(f"t{i}") for i in range(1, 8)],
            }
        )


def test_verdict_done():
    verdict = Verdict.model_validate({"verdict": "done"})

    assert verdict.verdict == "done"
    assert verdict.tasks == []


def test_verdict_rework_with_tasks():
    verdict = Verdict.model_validate({"verdict": "rework", "tasks": [_task()]})

    assert verdict.verdict == "rework"
    assert verdict.tasks[0].assignee == "Qwen"


def test_reject_extra_field():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate(
            {
                "version": 1,
                "strategy": "single",
                "goal": "Answer the user",
                "tasks": [_task()],
                "extra": True,
            }
        )

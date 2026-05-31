import pytest

from backend.services.pm.schema import TaskPlan, Verdict
from backend.services.pm.validator import ValidationError, validate_plan, validate_verdict


AVAILABLE_AGENTS = {"BugWe", "Claude", "Codex", "Qwen"}


def _task(task_id: str, *, assignee: str = "Qwen", depends_on=None):
    return {
        "id": task_id,
        "title": f"Task {task_id}",
        "assignee": assignee,
        "depends_on": list(depends_on or []),
        "done_when": f"Task {task_id} is complete",
    }


def _plan(*tasks, strategy="plan"):
    return TaskPlan.model_validate(
        {
            "version": 1,
            "strategy": strategy,
            "goal": "Finish the work",
            "tasks": list(tasks),
        }
    )


def test_happy_path_plan():
    plan = _plan(
        _task("t1", assignee="Claude"),
        _task("t2", assignee="BugWe", depends_on=["t1"]),
        _task("t3", assignee="Codex", depends_on=["t2"]),
    )

    validate_plan(plan, AVAILABLE_AGENTS)


def test_single_must_have_one_task():
    plan = _plan(_task("t1"), _task("t2"), strategy="single")

    with pytest.raises(ValidationError, match="single"):
        validate_plan(plan, AVAILABLE_AGENTS)


def test_unknown_assignee():
    plan = _plan(_task("t1", assignee="MissingAgent"))

    with pytest.raises(ValidationError, match="Unknown assignee"):
        validate_plan(plan, AVAILABLE_AGENTS)


def test_missing_dependency():
    plan = _plan(_task("t1", depends_on=["t99"]))

    with pytest.raises(ValidationError, match="missing dependency"):
        validate_plan(plan, AVAILABLE_AGENTS)


def test_cycle_detected():
    plan = _plan(_task("t1", depends_on=["t2"]), _task("t2", depends_on=["t1"]))

    with pytest.raises(ValidationError, match="cycle"):
        validate_plan(plan, AVAILABLE_AGENTS)


def test_verdict_rework_requires_tasks():
    verdict = Verdict.model_validate({"verdict": "rework"})

    with pytest.raises(ValidationError, match="rework"):
        validate_verdict(verdict, AVAILABLE_AGENTS)


def test_verdict_done_forbids_tasks():
    verdict = Verdict.model_validate({"verdict": "done", "tasks": [_task("t1")]})

    with pytest.raises(ValidationError, match="done"):
        validate_verdict(verdict, AVAILABLE_AGENTS)


def test_verdict_rework_can_depend_on_existing_task():
    verdict = Verdict.model_validate({"verdict": "rework", "tasks": [_task("t4", depends_on=["t2"])]})

    validate_verdict(verdict, AVAILABLE_AGENTS, existing_task_ids={"t1", "t2", "t3"})

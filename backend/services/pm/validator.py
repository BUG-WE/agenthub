"""Semantic validation for PM scheduler plans."""

from __future__ import annotations

from collections.abc import Iterable

from .schema import Strategy, Task, TaskGraph, TaskPlan, Verdict


class ValidationError(Exception):
    """Raised when a PM scheduler contract is structurally valid but unusable."""


def validate_plan(plan: TaskPlan, available_agents: set[str]) -> None:
    if plan.strategy is Strategy.SINGLE and len(plan.tasks) != 1:
        raise ValidationError("single strategy requires exactly one task")
    _validate_tasks(plan.tasks, available_agents)


def validate_task_graph(graph: TaskGraph) -> None:
    if graph.strategy is Strategy.SINGLE and len(graph.steps) != 1:
        raise ValidationError("single strategy requires exactly one step")
    task_like = [
        Task(
            id=step.id,
            title=step.title,
            assignee="_graph",
            depends_on=step.depends_on,
            done_when=step.done_when,
        )
        for step in graph.steps
    ]
    _validate_tasks(task_like, {"_graph"})


def validate_verdict(
    verdict: Verdict,
    available_agents: set[str],
    existing_task_ids: set[str] | None = None,
) -> None:
    if verdict.verdict == "done":
        if verdict.tasks:
            raise ValidationError("done verdict must not include tasks")
        return

    if not verdict.tasks:
        raise ValidationError("rework verdict requires at least one task")
    _validate_tasks(verdict.tasks, available_agents, external_task_ids=existing_task_ids)


def _validate_tasks(
    tasks: Iterable[Task],
    available_agents: set[str],
    external_task_ids: set[str] | None = None,
) -> None:
    task_list = list(tasks)
    task_by_id = {task.id: task for task in task_list}
    if len(task_by_id) != len(task_list):
        raise ValidationError("duplicate task id")

    external_ids = set(external_task_ids or set())
    known_ids = set(task_by_id) | external_ids
    for task in task_list:
        if task.assignee not in available_agents:
            raise ValidationError(f"Unknown assignee: {task.assignee}")
        for dep_id in task.depends_on:
            if dep_id not in known_ids:
                raise ValidationError(f"missing dependency {dep_id} for task {task.id}")

    _assert_acyclic(task_by_id)


def _assert_acyclic(task_by_id: dict[str, Task]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in visited:
            return
        if task_id in visiting:
            raise ValidationError("task graph contains a cycle")

        visiting.add(task_id)
        for dep_id in task_by_id[task_id].depends_on:
            if dep_id in task_by_id:
                visit(dep_id)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in task_by_id:
        visit(task_id)

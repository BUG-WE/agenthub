import pytest

from backend.services.pm.compat import parse_plan_json, parse_task_graph_json, parse_verdict_json


PLAN_JSON = """
{
  "version": 1,
  "strategy": "single",
  "goal": "Answer the user",
  "tasks": [
    {
      "id": "t1",
      "title": "Draft answer",
      "assignee": "Qwen",
      "depends_on": [],
      "done_when": "Return a concise answer"
    }
  ]
}
"""


def test_parse_clean_plan():
    plan = parse_plan_json(PLAN_JSON)

    assert plan.version == 1
    assert plan.tasks[0].assignee == "Qwen"


def test_parse_fenced_plan():
    plan = parse_plan_json(f"```json\n{PLAN_JSON}\n```")

    assert plan.strategy.value == "single"


def test_parse_garbage_raises():
    with pytest.raises(ValueError):
        parse_plan_json("not json at all")


def test_parse_verdict():
    verdict = parse_verdict_json('{"verdict": "done"}')

    assert verdict.verdict == "done"


def test_parse_task_graph():
    graph = parse_task_graph_json(
        '{"version":1,"strategy":"plan","goal":"ship",'
        '"steps":[{"id":"t1","title":"Draft","kind":"produce","depends_on":[],"done_when":"drafted"}]}'
    )

    assert graph.steps[0].kind == "produce"

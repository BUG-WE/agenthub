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


def test_parse_task_graph_normalizes_step_ids_and_dependencies():
    graph = parse_task_graph_json(
        '{"version":1,"strategy":"plan","goal":"评估 Pin 功能",'
        '"steps":['
        '{"id":"s1","title":"产品体验评估","kind":"analyze","depends_on":[],"done_when":"完成产品体验评估"},'
        '{"id":"s2","title":"前端实现评估","kind":"analyze","depends_on":[],"done_when":"完成前端实现评估"},'
        '{"id":"s3","title":"后端接口评估","kind":"analyze","depends_on":[],"done_when":"完成后端接口评估"},'
        '{"id":"s4","title":"优先级建议","kind":"summarize","depends_on":["s1","s2","s3"],"done_when":"给出优先级建议"}'
        ']}'
    )

    assert [step.id for step in graph.steps] == ["t1", "t2", "t3", "t4"]
    assert graph.steps[3].depends_on == ["t1", "t2", "t3"]

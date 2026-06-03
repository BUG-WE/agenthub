"""Lenient JSON parsing for PM scheduler LLM outputs."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel

from .schema import TaskGraph, TaskPlan, Verdict


TModel = TypeVar("TModel", bound=BaseModel)

_FENCED_JSON_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def _strip_fence(raw: str) -> str:
    match = _FENCED_JSON_RE.match(raw)
    return match.group(1).strip() if match else raw.strip()


def _extract_json_object(raw: str) -> str:
    text = _strip_fence(raw)
    if text.startswith("{") and text.endswith("}"):
        return text

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("No JSON object found in PM scheduler output")
    return text[start : end + 1]


def _parse_model(raw: str, model: type[TModel]) -> TModel:
    payload = json.loads(_extract_json_object(raw))
    payload = _normalize_task_ids(payload)
    return model.model_validate(payload)


def parse_plan_json(raw: str) -> TaskPlan:
    return _parse_model(raw, TaskPlan)


def parse_task_graph_json(raw: str) -> TaskGraph:
    return _parse_model(raw, TaskGraph)


def parse_verdict_json(raw: str) -> Verdict:
    return _parse_model(raw, Verdict)


def _normalize_task_ids(payload: object) -> object:
    if not isinstance(payload, dict):
        return payload

    item_key = "steps" if isinstance(payload.get("steps"), list) else "tasks" if isinstance(payload.get("tasks"), list) else None
    if item_key is None:
        return payload

    items = payload[item_key]
    id_map: dict[str, str] = {}
    used_ids: set[str] = set()
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        old_id = str(item.get("id") or "").strip()
        new_id = _normalized_task_id(old_id, index)
        if old_id:
            id_map[old_id] = new_id
        used_ids.add(new_id)
        item["id"] = new_id

    for item in items:
        if not isinstance(item, dict):
            continue
        depends_on = item.get("depends_on")
        if not isinstance(depends_on, list):
            continue
        item["depends_on"] = [
            id_map.get(str(dep_id), _normalized_task_id(str(dep_id), index + 1))
            for index, dep_id in enumerate(depends_on)
        ]

    return payload


def _normalized_task_id(value: str, fallback_index: int) -> str:
    stripped = str(value or "").strip()
    if re.fullmatch(r"t[0-9]+", stripped):
        return stripped
    match = re.fullmatch(r"(?:s|step|task|任务|步骤)[_-]?([0-9]+)", stripped, re.IGNORECASE)
    if match:
        return f"t{int(match.group(1))}"
    return f"t{fallback_index}"

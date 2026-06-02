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
    return model.model_validate(payload)


def parse_plan_json(raw: str) -> TaskPlan:
    return _parse_model(raw, TaskPlan)


def parse_task_graph_json(raw: str) -> TaskGraph:
    return _parse_model(raw, TaskGraph)


def parse_verdict_json(raw: str) -> Verdict:
    return _parse_model(raw, Verdict)

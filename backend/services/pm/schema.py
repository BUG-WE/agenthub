"""PM scheduler contracts: TaskPlan and Verdict."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


TASK_ID_PATTERN = r"^t[0-9]+$"


class Strategy(str, Enum):
    SINGLE = "single"
    PLAN = "plan"


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Task(_Base):
    id: str = Field(pattern=TASK_ID_PATTERN)
    title: str = Field(min_length=1, max_length=200)
    assignee: str = Field(min_length=1, max_length=64)
    depends_on: list[str] = Field(default_factory=list, max_length=10)
    done_when: str = Field(min_length=1, max_length=300)


class TaskStep(_Base):
    id: str = Field(pattern=TASK_ID_PATTERN)
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["produce", "write", "design", "review", "analyze", "summarize", "transform", "answer"]
    depends_on: list[str] = Field(default_factory=list, max_length=10)
    done_when: str = Field(min_length=1, max_length=300)


class TaskGraph(_Base):
    version: Literal[1]
    strategy: Strategy
    goal: str = Field(min_length=1, max_length=300)
    steps: list[TaskStep] = Field(min_length=1, max_length=6)


class TaskPlan(_Base):
    version: Literal[1]
    strategy: Strategy
    goal: str = Field(min_length=1, max_length=300)
    tasks: list[Task] = Field(min_length=1, max_length=6)


class Verdict(_Base):
    verdict: Literal["done", "rework"]
    tasks: list[Task] = Field(default_factory=list, max_length=6)

# AgentHub 调度器开发任务书

> **读者**：编码 agent（Codex / Claude Code / Codex CLI）
> **目标产出**：把 `_run_group_flow` 的硬编码链替换为 AHIR 解释器（LLM-as-Compiler）
> **代号**：AHIR (AgentHub Instruction Representation)
> **预计工时**：1.5 人日

本文档是**任务书**，不是设计评审稿。按章节顺序逐任务执行，每个任务有完整代码和自验证命令。

---

## 0. 环境与硬约束

### 0.1 工作目录

```
D:/MyProject/agenthub/
├── backend/        # FastAPI + SQLAlchemy 2.x + aiosqlite
├── frontend/       # React + Vite
├── docs/           # 本文档所在
└── agenthub.db     # SQLite 数据库
```

### 0.2 技术栈速查（已确认版本）

| 项 | 版本 | 重点 |
|----|------|------|
| Python | 3.11+ | 使用 `match` / `Annotated` / `Literal` |
| FastAPI | 0.115.0 | |
| SQLAlchemy | 2.0.49 | 异步 `AsyncSession`，**无 alembic**，schema 迁移走 `backend/database.py:init_db()` 里的 in-place `ALTER TABLE` |
| pydantic | 2.9.2 | 用 `discriminator` + `Annotated` 实现 ISA tagged union |
| openai SDK | 1.51.0 | |
| 数据库 | SQLite (`agenthub.db`) | aiosqlite |
| 测试框架 | **未配置** | 本任务需新建 `backend/tests/`、加 `pytest`/`pytest-asyncio` |

### 0.3 严禁事项（DO NOT）

1. ❌ **不要**引入 alembic — 沿用 `database.py:init_db` 的 `PRAGMA table_info` + `ALTER TABLE` 模式
2. ❌ **不要**修改 `_run_single_flow`（单聊路径），本次只动群聊
3. ❌ **不要**改动 `call_llm_stream` 签名 — 所有 agent 调用必须复用现有 `_stream_agent_reply`
4. ❌ **不要**删除原 `_run_group_flow` 的代码 — 它在 feature flag 关闭时是降级路径
5. ❌ **不要**在 `Orchestrator` system_prompt 中保留中文敬语或多余解释 — 严格按 §6 替换
6. ❌ **不要**让 ISA 输出包含 markdown 围栏 ```json，会导致 JSON 解析失败
7. ❌ **不要**在 PAR 块内嵌套 PAR（解释器拒绝执行）
8. ❌ **不要**用 `eval` / `exec` 解析条件表达式
9. ❌ **不要**在没跑通 §13 的 5 个 smoke case 前合并 PR

### 0.4 提交前必跑命令

```bash
cd D:/MyProject/agenthub/backend
.venv/Scripts/activate          # Windows
pip install pytest pytest-asyncio
pytest tests/ -v
python -c "from services.ahir.schema import Program; print('schema OK')"
python -m scripts.ahir_smoke    # §13
```

任一失败 → 不可合并。

---

## 1. 任务清单

按顺序执行。每个任务独立可验证。

| # | 任务 | 影响文件 | 工时 |
|---|------|---------|------|
| T1 | AHIR Schema（pydantic 模型） | 新建 `services/ahir/schema.py` | 1h |
| T2 | 静态校验器 | 新建 `services/ahir/validator.py` | 1h |
| T3 | LLM 输出容错解析 | 新建 `services/ahir/compat.py` | 0.5h |
| T4 | DB schema：`messages.kind` 字段 | 改 `models.py` + `database.py` | 0.5h |
| T5 | Dispatcher 新增广播辅助方法 | 改 `services/dispatcher.py` | 0.5h |
| T6 | AHIR 解释器 | 新建 `services/ahir/interpreter.py` | 2h |
| T7 | 主流程接入 + feature flag + 降级 | 改 `services/dispatcher.py` | 1h |
| T8 | Orchestrator system_prompt 替换 | 改 `agents/registry.py` | 0.5h |
| T9 | WebSocket 广播协议扩展 | 改 `routers/chat.py` + `schemas.py` | 0.5h |
| T10 | 单元测试 | 新建 `backend/tests/test_ahir_*.py` | 2h |
| T11 | Smoke 脚本 | 新建 `backend/scripts/ahir_smoke.py` | 1h |
| T12 | 前端组件（NoteBubble / PlanPanel） | 新建 `frontend/src/components/...` | 2h |

**P0（必须）**：T1–T11。**P1（可单独 PR）**：T12。

---

## 2. T1 — AHIR Schema

### 2.1 目标
定义 ISA 的 pydantic 模型，使任何不合法的 LLM 输出在 `Program.model_validate()` 阶段被拒绝。

### 2.2 新建文件

**路径**：`backend/services/ahir/__init__.py`

```python
"""AHIR (AgentHub Instruction Representation) — LLM-as-Compiler scheduler."""

from .schema import Program
from .validator import validate_program, ValidationError
from .interpreter import AHIRInterpreter, AHIRRuntimeError
from .compat import parse_program_json

__all__ = [
    "Program",
    "validate_program",
    "ValidationError",
    "AHIRInterpreter",
    "AHIRRuntimeError",
    "parse_program_json",
]
```

**路径**：`backend/services/ahir/schema.py`

```python
"""Pydantic models for AHIR instruction programs.

Any LLM-emitted program must pass `Program.model_validate()`. Static rules
beyond schema (slot reference checks, agent existence, etc.) live in
`validator.py`.
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ── Slot naming ──────────────────────────────────────────────────────────────
SLOT_PATTERN = r"^\$[a-z][a-z0-9_]*$"

# ── Enums ────────────────────────────────────────────────────────────────────
class Source(str, Enum):
    USER_MESSAGE = "user.message"
    USER_ATTACHMENTS = "user.attachments"
    SESSION_HISTORY = "session.history"


class PickField(str, Enum):
    CONTENT = "content"
    ARTIFACT_CODE = "artifact.code"
    ARTIFACT_LANGUAGE = "artifact.language"
    DEPLOYMENT_URL = "deployment.url"
    ERROR_MESSAGE = "error.message"


class CondOp(str, Enum):
    EXISTS = "exists"
    EQ = "eq"
    NE = "ne"
    CONTAINS = "contains"


# ── Instructions ─────────────────────────────────────────────────────────────
class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class LoadInst(_Base):
    op: Literal["LOAD"]
    src: str  # "user.message" | "user.attachments" | "session.history" | "literal:..."
    dst: str = Field(pattern=SLOT_PATTERN)

    @field_validator("src")
    @classmethod
    def _check_src(cls, v: str) -> str:
        if v.startswith("literal:"):
            return v
        if v in {s.value for s in Source}:
            return v
        raise ValueError(f"LOAD.src 不合法: {v!r}")


class PickInst(_Base):
    op: Literal["PICK"]
    src: str = Field(pattern=SLOT_PATTERN)
    field: PickField
    dst: str = Field(pattern=SLOT_PATTERN)


class CallInst(_Base):
    op: Literal["CALL"]
    agent: str = Field(min_length=1, max_length=64)
    in_: list[str] = Field(alias="in", max_length=6)
    dst: str = Field(pattern=SLOT_PATTERN)

    @field_validator("in_")
    @classmethod
    def _check_inputs(cls, v: list[str]) -> list[str]:
        import re
        for s in v:
            if not re.fullmatch(SLOT_PATTERN, s):
                raise ValueError(f"CALL.in 包含非法 slot 名: {s!r}")
        return v


class EmitInst(_Base):
    op: Literal["EMIT"]
    src: str = Field(pattern=SLOT_PATTERN)
    as_: str | None = Field(default=None, alias="as", max_length=64)


class NoteInst(_Base):
    op: Literal["NOTE"]
    text: str = Field(max_length=200)


class Cond(_Base):
    slot: str = Field(pattern=SLOT_PATTERN)
    field: PickField
    op: CondOp
    value: str | None = None


# 前向声明，IF / PAR body 中递归引用
Instruction = Annotated[
    Union[
        "LoadInst",
        "PickInst",
        "CallInst",
        "EmitInst",
        "ParInst",
        "IfInst",
        "NoteInst",
    ],
    Field(discriminator="op"),
]


class ParInst(_Base):
    op: Literal["PAR"]
    body: list[Instruction] = Field(min_length=2, max_length=4)

    @field_validator("body")
    @classmethod
    def _no_nested_par(cls, v: list[Instruction]) -> list[Instruction]:
        for inst in v:
            if isinstance(inst, ParInst):
                raise ValueError("PAR 不允许嵌套")
        return v


class IfInst(_Base):
    op: Literal["IF"]
    cond: Cond
    then: list[Instruction] = Field(min_length=1, max_length=10)
    else_: list[Instruction] | None = Field(default=None, alias="else", max_length=10)


# 解决前向引用
LoadInst.model_rebuild()
PickInst.model_rebuild()
CallInst.model_rebuild()
EmitInst.model_rebuild()
NoteInst.model_rebuild()
ParInst.model_rebuild()
IfInst.model_rebuild()


# ── Top-level program ────────────────────────────────────────────────────────
class Program(_Base):
    version: Literal[1]
    program: list[Instruction] = Field(min_length=1, max_length=20)
```

### 2.3 验证

```bash
cd backend
python - <<'PY'
from services.ahir.schema import Program
ok = {"version": 1, "program": [
    {"op": "LOAD", "src": "user.message", "dst": "$req"},
    {"op": "CALL", "agent": "Qwen", "in": ["$req"], "dst": "$out"},
    {"op": "EMIT", "src": "$out"},
]}
print("OK:", Program.model_validate(ok).program[0].op)

bad = {"version": 1, "program": [{"op": "LOAD", "src": "wat", "dst": "$x"}]}
try:
    Program.model_validate(bad)
    raise SystemExit("应该失败但通过了")
except Exception as e:
    print("拒绝非法 src:", type(e).__name__)
PY
```

**完成判据**：上述命令打印 `OK: LOAD` 和 `拒绝非法 src: ValidationError`。

---

## 3. T2 — 静态校验器

### 3.1 目标
在执行前一次性检查：slot 引用闭合、agent 存在、复杂度上限。

### 3.2 新建文件

**路径**：`backend/services/ahir/validator.py`

```python
"""Static validation of an AHIR Program — must run *before* interpretation."""
from __future__ import annotations

from .schema import (
    Program, Instruction,
    LoadInst, PickInst, CallInst, EmitInst, ParInst, IfInst, NoteInst,
)


class ValidationError(Exception):
    """Raised when a parsed program fails static checks."""


def validate_program(program: Program, available_agents: set[str]) -> None:
    """Raise ValidationError if program violates any static rule.

    Static rules:
      1. Every referenced slot ($x) must be defined by an earlier LOAD/PICK/CALL
         (taking PAR concurrency into account: slots written inside a PAR body
         are NOT visible to siblings, only to subsequent top-level inst).
      2. No slot may be written twice (SSA).
      3. Every CALL.agent must exist in `available_agents`.
      4. Total instruction count (including nested) <= 30.
    """
    defined: set[str] = set()
    counter = [0]

    def _walk(insts: list[Instruction], scope_writes: set[str]) -> None:
        for inst in insts:
            counter[0] += 1
            if counter[0] > 30:
                raise ValidationError("指令总数超过 30")
            _check_one(inst, scope_writes)

    def _check_one(inst: Instruction, scope_writes: set[str]) -> None:
        match inst:
            case LoadInst(dst=dst):
                _write(dst, scope_writes)

            case PickInst(src=src, dst=dst):
                _read(src)
                _write(dst, scope_writes)

            case CallInst(agent=agent, in_=ins, dst=dst):
                if agent not in available_agents:
                    raise ValidationError(f"未知 agent: {agent!r}")
                for s in ins:
                    _read(s)
                _write(dst, scope_writes)

            case EmitInst(src=src):
                _read(src)

            case NoteInst():
                pass

            case ParInst(body=body):
                # 各分支独立看到外层 defined，分支间互相不可见
                local_sets: list[set[str]] = []
                for child in body:
                    sub = set()
                    _check_one(child, sub)
                    local_sets.append(sub)
                # 全部完成后才合并写入 defined
                for s in local_sets:
                    for name in s:
                        if name in defined:
                            raise ValidationError(f"slot 被多次写入: {name}")
                        defined.add(name)

            case IfInst(cond=cond, then=then, else_=else_):
                _read(cond.slot)
                # then/else 内部写入只在分支内可见 —— 为了简化，
                # 我们要求两个分支写入的 slot 名相同才视为已定义
                t_writes: set[str] = set()
                _walk(then, t_writes)
                e_writes: set[str] = set()
                if else_:
                    _walk(else_, e_writes)
                # 只把两边都写的 slot 算作 IF 之后可见
                common = t_writes & e_writes
                for name in common:
                    defined.add(name)

    def _read(slot: str) -> None:
        if slot not in defined:
            raise ValidationError(f"引用未定义 slot: {slot}")

    def _write(slot: str, scope_writes: set[str]) -> None:
        if slot in defined or slot in scope_writes:
            raise ValidationError(f"slot 被多次写入: {slot}")
        scope_writes.add(slot)
        defined.add(slot)

    top_writes: set[str] = set()
    _walk(program.program, top_writes)
```

### 3.3 验证

```bash
python - <<'PY'
from services.ahir.schema import Program
from services.ahir.validator import validate_program, ValidationError

agents = {"BugWe", "Qwen", "Claude"}

# 合法
p = Program.model_validate({"version": 1, "program": [
    {"op": "LOAD", "src": "user.message", "dst": "$r"},
    {"op": "CALL", "agent": "Qwen", "in": ["$r"], "dst": "$o"},
    {"op": "EMIT", "src": "$o"},
]})
validate_program(p, agents)
print("legal OK")

# 引用未定义
p = Program.model_validate({"version": 1, "program": [
    {"op": "EMIT", "src": "$nope"},
]})
try:
    validate_program(p, agents)
    raise SystemExit("应失败")
except ValidationError as e:
    print("ref undef OK:", e)

# 未知 agent
p = Program.model_validate({"version": 1, "program": [
    {"op": "LOAD", "src": "user.message", "dst": "$r"},
    {"op": "CALL", "agent": "GPT5", "in": ["$r"], "dst": "$o"},
]})
try:
    validate_program(p, agents)
    raise SystemExit("应失败")
except ValidationError as e:
    print("unknown agent OK:", e)
PY
```

**完成判据**：三行都打印 OK。

---

## 4. T3 — LLM 输出容错解析

### 4.1 目标
处理 LLM 偶发的 markdown 围栏、前后多余文本，提取出干净 JSON。

### 4.2 新建文件

**路径**：`backend/services/ahir/compat.py`

```python
"""Best-effort JSON extraction from LLM outputs."""
from __future__ import annotations

import json
import re

from .schema import Program


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def parse_program_json(raw: str) -> Program:
    """Try multiple strategies to extract a Program JSON from raw LLM output.

    Strategies (in order):
      1. Whole input is valid JSON.
      2. Largest fenced ```json ... ``` block.
      3. Substring from first `{` to last `}`.

    Raises:
      ValueError if no strategy yields valid Program.
    """
    candidates: list[str] = [raw.strip()]

    fences = _FENCE_RE.findall(raw)
    candidates.extend(f.strip() for f in fences)

    first = raw.find("{")
    last = raw.rfind("}")
    if first != -1 and last > first:
        candidates.append(raw[first:last + 1])

    last_err: Exception | None = None
    for c in candidates:
        if not c:
            continue
        try:
            data = json.loads(c)
        except json.JSONDecodeError as e:
            last_err = e
            continue
        try:
            return Program.model_validate(data)
        except Exception as e:
            last_err = e
            continue

    raise ValueError(f"无法从 LLM 输出解析 Program: {last_err}")
```

### 4.3 验证

```bash
python - <<'PY'
from services.ahir.compat import parse_program_json

raw = """好的，这是计划：
```json
{"version": 1, "program": [
  {"op": "LOAD", "src": "user.message", "dst": "$r"},
  {"op": "EMIT", "src": "$r"}
]}
```
希望对您有帮助。"""
p = parse_program_json(raw)
print("OK, ops:", [i.op for i in p.program])
PY
```

**完成判据**：输出 `OK, ops: ['LOAD', 'EMIT']`。

---

## 5. T4 — DB Schema：`messages.kind`

### 5.1 目标
给 `ChatMessage` 加 `kind` 字段以区分普通消息 / NOTE 旁白 / 程序展示 / 降级提示。

### 5.2 修改 `backend/models.py`

在 `ChatMessage` 类中，**`reasoning` 字段之后**插入：

```python
    # AHIR scheduler 消息类型分类：
    # "message" 普通 agent/用户消息（默认，向后兼容）
    # "note"    Orchestrator NOTE 旁白
    # "program" Orchestrator 输出的 AHIR 程序（折叠面板展示）
    # "branch"  IF 命中分支提示
    # "fallback" 调度器降级提示
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="message")
```

### 5.3 修改 `backend/database.py`

在 `init_db()` 中，紧跟在现有 `if message_columns and "reasoning" not in message_columns:` 块之后，追加：

```python
            if message_columns and "kind" not in message_columns:
                await conn.execute(text(
                    "ALTER TABLE messages ADD COLUMN kind VARCHAR(16) NOT NULL DEFAULT 'message'"
                ))
```

### 5.4 验证

```bash
cd backend
python -c "
import asyncio
from database import init_db, engine
from sqlalchemy import text
async def main():
    await init_db()
    async with engine.begin() as conn:
        rows = await conn.execute(text('PRAGMA table_info(messages)'))
        cols = [r[1] for r in rows]
        assert 'kind' in cols, cols
        print('kind 字段已就位')
asyncio.run(main())
"
```

**完成判据**：打印 `kind 字段已就位`。

### 5.5 修改 `backend/schemas.py`

找到 `serialize_message`（或类似序列化 ChatMessage 的函数），在返回 dict 中加入：
```python
"kind": message.kind,
```

如果找不到对应函数，全文搜 `"sender"` 找到序列化点。

---

## 6. T5 — Dispatcher 广播辅助方法

### 6.1 目标
为 EMIT / NOTE 指令提供两个不走 `_stream_agent_reply` 的轻量广播方法。

### 6.2 修改 `backend/services/dispatcher.py`

在 `AgentDispatcher` 类内、`_broadcast` 方法之后插入：

```python
    async def broadcast_note(
        self,
        db_session: AsyncSession,
        session: ChatSession,
        text: str,
    ) -> ChatMessage:
        """Persist + broadcast an Orchestrator NOTE bubble. Returns the row."""
        message = ChatMessage(
            session_id=session.id,
            sender="Orchestrator",
            avatar="\U0001F4DD",  # 📝
            content=text,
            is_user=False,
            kind="note",
        )
        db_session.add(message)
        await db_session.flush()
        await self._broadcast(db_session, session.id, serialize_message(message))
        return message

    async def broadcast_synthetic(
        self,
        db_session: AsyncSession,
        session: ChatSession,
        content: str,
        sender: str,
        kind: str = "message",
    ) -> ChatMessage:
        """Persist + broadcast a synthetic message (EMIT of non-CALL slot)."""
        message = ChatMessage(
            session_id=session.id,
            sender=sender,
            avatar=avatar_for_sender(sender),
            content=content,
            is_user=False,
            kind=kind,
        )
        db_session.add(message)
        await db_session.flush()
        await self._broadcast(db_session, session.id, serialize_message(message))
        return message
```

### 6.3 验证
跳到 T10 单测后一起验证。

---

## 7. T6 — AHIR 解释器

### 7.1 目标
实现 8 条指令的执行引擎。复用 `_stream_agent_reply` 处理 CALL。

### 7.2 新建文件

**路径**：`backend/services/ahir/interpreter.py`

```python
"""AHIR program interpreter — pure executor, zero scheduling policy."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from ...models import ChatSession
from .schema import (
    Program, Instruction, Cond, CondOp,
    LoadInst, PickInst, CallInst, EmitInst, ParInst, IfInst, NoteInst,
)

if TYPE_CHECKING:
    from ..dispatcher import AgentDispatcher


class AHIRRuntimeError(Exception):
    """Raised when the interpreter hits an unrecoverable runtime issue."""


@dataclass
class Slot:
    value: Any
    type: str
    origin: str
    origin_agent: str | None = None


@dataclass
class _Sources:
    user_message: str
    user_attachments: list[dict] = field(default_factory=list)
    session_history: list[dict] = field(default_factory=list)


class AHIRInterpreter:
    def __init__(
        self,
        dispatcher: "AgentDispatcher",
        session: ChatSession,
        db_session: AsyncSession,
        user_message: str,
        user_attachments: list[dict],
        session_history: list[dict],
    ) -> None:
        self.d = dispatcher
        self.session = session
        self.db = db_session
        self.slots: dict[str, Slot] = {}
        self.sources = _Sources(
            user_message=user_message,
            user_attachments=user_attachments,
            session_history=session_history[-5:],
        )

    async def run(self, program: Program) -> None:
        await self._exec_block(program.program)

    async def _exec_block(self, block: list[Instruction]) -> None:
        for inst in block:
            await self._exec(inst)

    async def _exec(self, inst: Instruction) -> None:
        if isinstance(inst, LoadInst):
            await self._exec_load(inst)
        elif isinstance(inst, PickInst):
            await self._exec_pick(inst)
        elif isinstance(inst, CallInst):
            await self._exec_call(inst)
        elif isinstance(inst, EmitInst):
            await self._exec_emit(inst)
        elif isinstance(inst, NoteInst):
            await self._exec_note(inst)
        elif isinstance(inst, ParInst):
            await self._exec_par(inst)
        elif isinstance(inst, IfInst):
            await self._exec_if(inst)
        else:
            raise AHIRRuntimeError(f"unknown opcode: {inst!r}")

    # ── 指令实现 ─────────────────────────────────────────────────────────

    async def _exec_load(self, inst: LoadInst) -> None:
        if inst.src.startswith("literal:"):
            val: Any = inst.src[len("literal:"):]
            t = "text"
        elif inst.src == "user.message":
            val = self.sources.user_message
            t = "text"
        elif inst.src == "user.attachments":
            val = self.sources.user_attachments
            t = "attachments"
        elif inst.src == "session.history":
            val = self.sources.session_history
            t = "history"
        else:
            raise AHIRRuntimeError(f"unknown source: {inst.src!r}")
        self.slots[inst.dst] = Slot(value=val, type=t, origin="LOAD")

    async def _exec_pick(self, inst: PickInst) -> None:
        src = self._must_get(inst.src)
        val = _pick_field(src.value, inst.field.value)
        self.slots[inst.dst] = Slot(
            value=val,
            type=_field_type(inst.field.value),
            origin=f"PICK from {inst.src}.{inst.field.value}",
        )

    async def _exec_call(self, inst: CallInst) -> None:
        inputs = [self._must_get(s) for s in inst.in_]
        prompt_messages = _build_prompt_messages(inputs, agent_name=inst.agent)
        state = await self.d._stream_agent_reply(
            session=self.session,
            model_name=inst.agent,
            history=prompt_messages,
            user_content="",
            db_session=self.db,
        )
        self.slots[inst.dst] = Slot(
            value={
                "content": state.content,
                "artifact": state.artifact,
                "deployment": state.deployment,
            },
            type="agent_output",
            origin=f"CALL {inst.agent}",
            origin_agent=inst.agent,
        )

    async def _exec_emit(self, inst: EmitInst) -> None:
        slot = self._must_get(inst.src)
        if slot.origin.startswith("CALL"):
            return  # 已经流式广播过
        sender = inst.as_ or slot.origin_agent or "Orchestrator"
        content = slot.value if isinstance(slot.value, str) else str(slot.value)
        await self.d.broadcast_synthetic(
            db_session=self.db,
            session=self.session,
            content=content,
            sender=sender,
        )

    async def _exec_note(self, inst: NoteInst) -> None:
        await self.d.broadcast_note(
            db_session=self.db,
            session=self.session,
            text=inst.text,
        )

    async def _exec_par(self, inst: ParInst) -> None:
        await asyncio.gather(*(self._exec(child) for child in inst.body))

    async def _exec_if(self, inst: IfInst) -> None:
        if self._eval_cond(inst.cond):
            await self.d.broadcast_note(self.db, self.session, "分支: then")
            await self._exec_block(inst.then)
        elif inst.else_ is not None:
            await self.d.broadcast_note(self.db, self.session, "分支: else")
            await self._exec_block(inst.else_)

    # ── 辅助 ─────────────────────────────────────────────────────────────

    def _must_get(self, name: str) -> Slot:
        slot = self.slots.get(name)
        if slot is None:
            raise AHIRRuntimeError(f"未定义 slot: {name}")
        return slot

    def _eval_cond(self, cond: Cond) -> bool:
        try:
            slot = self._must_get(cond.slot)
            value = _pick_field(slot.value, cond.field.value)
        except Exception:
            return False
        if cond.op == CondOp.EXISTS:
            return value is not None and value != ""
        if cond.op == CondOp.EQ:
            return str(value) == (cond.value or "")
        if cond.op == CondOp.NE:
            return str(value) != (cond.value or "")
        if cond.op == CondOp.CONTAINS:
            return (cond.value or "") in str(value or "")
        return False


# ── module-level helpers ────────────────────────────────────────────────────

def _pick_field(value: Any, field: str) -> Any:
    """Extract a dotted field path from an agent_output dict or plain value."""
    if not isinstance(value, dict):
        return value if field == "content" else None
    parts = field.split(".")
    cur: Any = value
    for p in parts:
        if isinstance(cur, dict):
            cur = cur.get(p)
        else:
            return None
    return cur


def _field_type(field: str) -> str:
    if field.startswith("artifact"):
        return "code" if field.endswith("code") else "text"
    if field.startswith("deployment"):
        return "url"
    if field == "error.message":
        return "error"
    return "text"


def _build_prompt_messages(inputs: list[Slot], agent_name: str) -> list[dict]:
    """Compose messages array fed to `call_llm_stream` via `_stream_agent_reply`.

    The agent's own system_prompt is added downstream by `call_llm_stream`,
    so here we only emit user/assistant turns describing the inputs.
    """
    msgs: list[dict] = [{
        "role": "system",
        "content": (
            f"你被 Orchestrator 调度执行任务。下面是你的输入材料，"
            f"按你在 AgentHub 中的角色（{agent_name}）直接产出结果。"
        ),
        "sender": "AgentHub",
    }]
    for i, slot in enumerate(inputs, 1):
        msgs.append({
            "role": "user",
            "content": _format_slot_for_prompt(slot, idx=i),
            "sender": "User" if slot.origin == "LOAD" else (slot.origin_agent or "Orchestrator"),
        })
    msgs.append({
        "role": "user",
        "content": "请基于以上输入完成你的角色任务，直接输出最终结果。",
        "sender": "User",
    })
    return msgs


def _format_slot_for_prompt(slot: Slot, idx: int) -> str:
    if slot.type == "agent_output" and isinstance(slot.value, dict):
        body = slot.value.get("content", "")
        return f"[输入 {idx} · 来自 {slot.origin_agent}]\n{body}"
    if slot.type == "code":
        return f"[输入 {idx} · 代码]\n```\n{slot.value}\n```"
    if isinstance(slot.value, (list, dict)):
        import json
        return f"[输入 {idx}]\n{json.dumps(slot.value, ensure_ascii=False)}"
    return f"[输入 {idx}]\n{slot.value}"
```

### 7.3 验证
T10 单测覆盖。

---

## 8. T7 — 主流程接入 + Feature Flag + 降级

### 8.1 目标
在 `_run_group_flow` 入口处尝试走 AHIR，失败任何环节均回退到原硬编码链。

### 8.2 修改 `backend/services/dispatcher.py`

**(a) 文件顶部 import 区域，追加**：

```python
import os
import logging

from .ahir import (
    AHIRInterpreter, AHIRRuntimeError,
    parse_program_json, validate_program, ValidationError,
)
from ..agents.registry import list_agents

_logger = logging.getLogger(__name__)
USE_AHIR = os.getenv("AGENTHUB_USE_AHIR", "false").lower() in {"1", "true", "yes"}
```

**(b) 改 `_run_group_flow`**：把现有方法体**整体改名**为 `_run_group_flow_legacy`（**保留所有代码**作为降级路径），然后新增 `_run_group_flow`：

```python
    async def _run_group_flow(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> None:
        if not USE_AHIR:
            return await self._run_group_flow_legacy(session, history, user_content, db_session)

        try:
            await self._run_group_flow_ahir(session, history, user_content, db_session)
        except (ValidationError, AHIRRuntimeError, ValueError) as e:
            _logger.warning("AHIR 调度失败，降级到 legacy: %s", e)
            await self.broadcast_synthetic(
                db_session, session,
                content=f"⚠️ 调度器降级：{e}",
                sender="AgentHub",
                kind="fallback",
            )
            await self._run_group_flow_legacy(session, history, user_content, db_session)

    async def _run_group_flow_ahir(
        self,
        session: ChatSession,
        history: list[dict[str, Any]],
        user_content: str,
        db_session: AsyncSession,
    ) -> None:
        # 1. 调 Orchestrator 拿 JSON 程序
        prompt_history = self._build_prompt_messages(history, user_content)
        orchestrator_state = await self._stream_agent_reply(
            session=session,
            model_name="Orchestrator",
            history=prompt_history,
            user_content=user_content,
            db_session=db_session,
        )

        # 2. 解析 + 校验
        program = parse_program_json(orchestrator_state.content)
        available = {a.name for a in list_agents(enabled_only=True)} | {"Orchestrator"}
        validate_program(program, available)

        # 3. 持久化程序本体（kind=program）便于前端折叠展示
        import json as _json
        await self.broadcast_synthetic(
            db_session, session,
            content=_json.dumps(program.model_dump(by_alias=True), ensure_ascii=False),
            sender="Orchestrator",
            kind="program",
        )

        # 4. 拿最新一条用户消息的附件
        latest = await self._latest_user_message(db_session, session.id)
        attachments = (latest.attachments if latest else None) or []

        # 5. 执行
        interpreter = AHIRInterpreter(
            dispatcher=self,
            session=session,
            db_session=db_session,
            user_message=user_content,
            user_attachments=attachments,
            session_history=history,
        )
        await interpreter.run(program)
```

### 8.3 验证

启动 backend，开关 flag 各跑一次：

```bash
# 关 flag — 应保持现状（硬编码链）
AGENTHUB_USE_AHIR=false python -m uvicorn backend.main:app --port 8000
# 创建群聊，发一条消息，确认 N 个 group_chain agent 全跑

# 开 flag — 应走 AHIR
AGENTHUB_USE_AHIR=true  python -m uvicorn backend.main:app --port 8000
# 同上消息，确认 Orchestrator 输出 JSON，且后续 agent 按程序顺序调用
```

---

## 9. T8 — 替换 Orchestrator System Prompt

### 9.1 修改 `backend/agents/registry.py`

定位到第 110–124 行的 `Orchestrator` AgentMeta，把 `system_prompt` 字段替换为：

```python
        system_prompt=(
            "你是 AgentHub 的指令编译器 (Orchestrator)。你的任务是把用户需求"
            "编译成 AHIR 指令程序，dispatcher 会逐条执行。\n\n"
            "## 输出规则\n"
            "只输出一个 JSON 对象，结构 {\"version\": 1, \"program\": [...]}。"
            "禁止任何额外文本、markdown 围栏、解释、思考过程。\n\n"
            "## 可用指令（只能用这 8 条）\n"
            "- LOAD  src -> $slot     # src: user.message | user.attachments | session.history | literal:\"...\"\n"
            "- PICK  $slot.field -> $slot   # field: content | artifact.code | artifact.language | deployment.url | error.message\n"
            "- CALL  agent($in...) -> $slot\n"
            "- EMIT  $slot     # 非 CALL 来源的 slot 才需要 EMIT；CALL 已自动流式广播\n"
            "- PAR   { body }  # 并发，body 2-4 条，不能嵌套\n"
            "- IF    cond THEN {...} ELSE {...}\n"
            "- NOTE  \"...\"   # 旁白，给用户看你的思路\n\n"
            "## 可用 agent\n"
            "- BugWe        代码生成、Bug 修复\n"
            "- Claude       深度推理、复杂决策、多方案选优\n"
            "- Codex        代码审查\n"
            "- Claude Code  本地编程 agent（带工具）\n"
            "- Codex CLI    本地编码 agent\n"
            "- Qwen         中文对话、翻译\n\n"
            "## Slot 规则\n"
            "- 命名 $小写_下划线，必须以 $ 开头\n"
            "- 一次写入不可覆盖\n"
            "- 引用未定义 slot = 编译错误，会被 dispatcher 拒绝\n\n"
            "## 编译策略\n"
            "1. 简单问题 → 单 CALL + EMIT\n"
            "2. 需要多视角 → PAR 并发，结果交 Claude 汇总\n"
            "3. 中间产物对用户有价值 → CALL 已自动广播，不必 EMIT\n"
            "4. 不确定下一步 → 用 IF 分支判产物字段，不要猜\n"
            "5. program 长度 ≤ 20 条；PAR body ≤ 4 条\n"
            "6. 写 1-2 条 NOTE 让用户看到你的编译思路\n\n"
            "## 反例\n"
            "× 不分析意图就把所有 agent 串一遍\n"
            "× 输出 markdown 围栏 ```json\n"
            "× JSON 外有任何文字\n"
        ),
```

---

## 10. T9 — WebSocket 协议扩展

### 10.1 修改 `backend/schemas.py`

在 `serialize_message` 中确保 `kind` 字段出现在 payload 顶层。如果使用 pydantic 模型序列化，加 `kind: str = "message"` 字段。

### 10.2 修改 `backend/routers/chat.py`

无须改协议主体——payload 多一个 `kind` 字段即可，前端依据 `kind` 决定渲染分支。

---

## 11. T10 — 单元测试

### 11.1 准备

```bash
cd D:/MyProject/agenthub/backend
pip install pytest==8.3.3 pytest-asyncio==0.24.0
```

新建 `backend/pytest.ini`：

```ini
[pytest]
asyncio_mode = auto
pythonpath = ..
```

新建 `backend/tests/__init__.py`（空文件）。

### 11.2 新建 `backend/tests/test_ahir_schema.py`

```python
import pytest
from pydantic import ValidationError as PydValErr
from backend.services.ahir.schema import Program


def _wrap(insts):
    return {"version": 1, "program": insts}


def test_minimal_program():
    p = Program.model_validate(_wrap([
        {"op": "LOAD", "src": "user.message", "dst": "$r"},
        {"op": "EMIT", "src": "$r"},
    ]))
    assert len(p.program) == 2


def test_par_block():
    p = Program.model_validate(_wrap([
        {"op": "LOAD", "src": "user.message", "dst": "$r"},
        {"op": "PAR", "body": [
            {"op": "CALL", "agent": "BugWe", "in": ["$r"], "dst": "$a"},
            {"op": "CALL", "agent": "Codex", "in": ["$r"], "dst": "$b"},
        ]},
    ]))
    assert p.program[1].op == "PAR"


def test_reject_nested_par():
    with pytest.raises(PydValErr):
        Program.model_validate(_wrap([
            {"op": "PAR", "body": [
                {"op": "PAR", "body": [
                    {"op": "NOTE", "text": "x"},
                    {"op": "NOTE", "text": "y"},
                ]},
                {"op": "NOTE", "text": "z"},
            ]},
        ]))


def test_reject_bad_slot_name():
    with pytest.raises(PydValErr):
        Program.model_validate(_wrap([
            {"op": "LOAD", "src": "user.message", "dst": "noPrefix"},
        ]))


def test_reject_bad_source():
    with pytest.raises(PydValErr):
        Program.model_validate(_wrap([
            {"op": "LOAD", "src": "weird.thing", "dst": "$r"},
        ]))
```

### 11.3 新建 `backend/tests/test_ahir_validator.py`

```python
import pytest
from backend.services.ahir.schema import Program
from backend.services.ahir.validator import validate_program, ValidationError

AGENTS = {"BugWe", "Codex", "Qwen", "Claude"}


def _p(insts):
    return Program.model_validate({"version": 1, "program": insts})


def test_happy_path():
    validate_program(_p([
        {"op": "LOAD", "src": "user.message", "dst": "$r"},
        {"op": "CALL", "agent": "Qwen", "in": ["$r"], "dst": "$o"},
        {"op": "EMIT", "src": "$o"},
    ]), AGENTS)


def test_undefined_slot():
    with pytest.raises(ValidationError, match="未定义"):
        validate_program(_p([
            {"op": "EMIT", "src": "$nope"},
        ]), AGENTS)


def test_unknown_agent():
    with pytest.raises(ValidationError, match="未知 agent"):
        validate_program(_p([
            {"op": "LOAD", "src": "user.message", "dst": "$r"},
            {"op": "CALL", "agent": "GPT5", "in": ["$r"], "dst": "$o"},
        ]), AGENTS)


def test_double_write():
    with pytest.raises(ValidationError, match="多次写入"):
        validate_program(_p([
            {"op": "LOAD", "src": "user.message", "dst": "$r"},
            {"op": "LOAD", "src": "user.message", "dst": "$r"},
        ]), AGENTS)


def test_par_sibling_isolation():
    # PAR 内不同分支看不到对方的 slot
    with pytest.raises(ValidationError, match="未定义"):
        validate_program(_p([
            {"op": "LOAD", "src": "user.message", "dst": "$r"},
            {"op": "PAR", "body": [
                {"op": "CALL", "agent": "BugWe", "in": ["$r"], "dst": "$a"},
                {"op": "EMIT", "src": "$a"},  # 同级看不到 $a
            ]},
        ]), AGENTS)
```

### 11.4 新建 `backend/tests/test_ahir_compat.py`

```python
import pytest
from backend.services.ahir.compat import parse_program_json


def test_clean_json():
    raw = '{"version":1,"program":[{"op":"NOTE","text":"hi"}]}'
    p = parse_program_json(raw)
    assert p.program[0].op == "NOTE"


def test_fenced_json():
    raw = "前言\n```json\n{\"version\":1,\"program\":[{\"op\":\"NOTE\",\"text\":\"hi\"}]}\n```\n尾巴"
    p = parse_program_json(raw)
    assert p.program[0].op == "NOTE"


def test_garbage_raises():
    with pytest.raises(ValueError):
        parse_program_json("this is not json at all 完全不是")
```

### 11.5 新建 `backend/tests/test_ahir_interpreter.py`

```python
import pytest
from unittest.mock import AsyncMock, MagicMock

from backend.services.ahir.schema import Program
from backend.services.ahir.interpreter import AHIRInterpreter
from backend.services.dispatcher import _StreamState


def _mock_dispatcher():
    d = MagicMock()
    async def _fake_call(*, session, model_name, history, user_content, db_session):
        return _StreamState(content=f"reply from {model_name}", artifact=None, deployment=None)
    d._stream_agent_reply = AsyncMock(side_effect=_fake_call)
    d.broadcast_note = AsyncMock()
    d.broadcast_synthetic = AsyncMock()
    return d


@pytest.mark.asyncio
async def test_single_call_emit():
    d = _mock_dispatcher()
    session = MagicMock()
    p = Program.model_validate({"version": 1, "program": [
        {"op": "LOAD", "src": "user.message", "dst": "$r"},
        {"op": "CALL", "agent": "Qwen", "in": ["$r"], "dst": "$o"},
    ]})
    interp = AHIRInterpreter(d, session, MagicMock(), "hello", [], [])
    await interp.run(p)
    assert d._stream_agent_reply.await_count == 1


@pytest.mark.asyncio
async def test_par_runs_concurrently():
    d = _mock_dispatcher()
    p = Program.model_validate({"version": 1, "program": [
        {"op": "LOAD", "src": "user.message", "dst": "$r"},
        {"op": "PAR", "body": [
            {"op": "CALL", "agent": "BugWe", "in": ["$r"], "dst": "$a"},
            {"op": "CALL", "agent": "Codex", "in": ["$r"], "dst": "$b"},
        ]},
    ]})
    interp = AHIRInterpreter(d, MagicMock(), MagicMock(), "hi", [], [])
    await interp.run(p)
    assert d._stream_agent_reply.await_count == 2


@pytest.mark.asyncio
async def test_note_broadcasts():
    d = _mock_dispatcher()
    p = Program.model_validate({"version": 1, "program": [
        {"op": "NOTE", "text": "thinking"},
        {"op": "LOAD", "src": "user.message", "dst": "$r"},
    ]})
    interp = AHIRInterpreter(d, MagicMock(), MagicMock(), "hi", [], [])
    await interp.run(p)
    d.broadcast_note.assert_awaited()


@pytest.mark.asyncio
async def test_if_branches():
    d = _mock_dispatcher()
    # CALL 假产物始终 content="reply from X"，所以 contains "reply" 命中 then
    p = Program.model_validate({"version": 1, "program": [
        {"op": "LOAD", "src": "user.message", "dst": "$r"},
        {"op": "CALL", "agent": "BugWe", "in": ["$r"], "dst": "$o"},
        {"op": "IF",
         "cond": {"slot": "$o", "field": "content", "op": "contains", "value": "reply"},
         "then": [{"op": "NOTE", "text": "hit-then"}],
         "else": [{"op": "NOTE", "text": "hit-else"}]},
    ]})
    interp = AHIRInterpreter(d, MagicMock(), MagicMock(), "hi", [], [])
    await interp.run(p)
    texts = [c.kwargs.get("text") or c.args[2] for c in d.broadcast_note.await_args_list]
    assert any("hit-then" in t for t in texts)
```

### 11.6 运行
```bash
cd backend && pytest tests/ -v
```

**完成判据**：所有用例通过。

---

## 12. T11 — Smoke 脚本

### 12.1 新建 `backend/scripts/__init__.py`（空）

### 12.2 新建 `backend/scripts/ahir_smoke.py`

```python
"""End-to-end smoke test against a running backend with USE_AHIR=true.

Run after starting `uvicorn backend.main:app --port 8000` with the flag set.
"""
import asyncio
import json
import os
import sys
from pathlib import Path
import httpx
import websockets


BASE_URL = os.getenv("AHIR_SMOKE_URL", "http://localhost:8000")
WS_URL = BASE_URL.replace("http", "ws") + "/ws/chat"


SMOKE_CASES = [
    ("简单问答", "用中文解释什么是 RAG？"),
    ("修 bug", "我有一个 Python 函数死循环了，帮我修一下：while True: pass"),
    ("代码 review", "审一下这段 SQL: SELECT * FROM users"),
    ("多视角", "设计一个微博点赞系统，先给方案再 review"),
    ("纯闲聊", "今天心情不好"),
]


async def run_one(label: str, prompt: str) -> dict:
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30) as client:
        r = await client.post("/api/sessions", json={
            "name": f"smoke-{label}",
            "type": "group",
            "agents": ["Orchestrator", "BugWe", "Codex", "Qwen", "Claude"],
        })
        r.raise_for_status()
        sid = r.json()["id"]

    received: list[dict] = []
    async with websockets.connect(f"{WS_URL}/{sid}") as ws:
        await ws.send(json.dumps({"type": "user_message", "content": prompt}))
        try:
            for _ in range(200):
                msg = await asyncio.wait_for(ws.recv(), timeout=60)
                received.append(json.loads(msg))
                if json.loads(msg).get("done"):
                    break
        except asyncio.TimeoutError:
            pass

    kinds = [m.get("kind", "message") for m in received]
    return {
        "label": label,
        "total_events": len(received),
        "has_program": "program" in kinds,
        "has_note": "note" in kinds,
        "fell_back": "fallback" in kinds,
    }


async def main() -> int:
    results = []
    for label, prompt in SMOKE_CASES:
        try:
            r = await run_one(label, prompt)
            results.append(r)
            print(f"[OK] {label}: {r}")
        except Exception as e:
            print(f"[FAIL] {label}: {e}")
            results.append({"label": label, "error": str(e)})

    out = Path(__file__).resolve().parents[2] / "metrics" / "ahir_smoke.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in results))

    fallback_rate = sum(1 for r in results if r.get("fell_back")) / len(results)
    print(f"\n降级率: {fallback_rate:.0%}")
    return 0 if fallback_rate <= 0.4 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
```

### 12.3 运行
```bash
AGENTHUB_USE_AHIR=true uvicorn backend.main:app --port 8000 &
sleep 3
python -m backend.scripts.ahir_smoke
```

**完成判据**：降级率 ≤ 40%（首次跑通可放宽到 60%，随后调 Orchestrator prompt 优化）。

---

## 13. T12 — 前端组件（P1，可单独 PR）

### 13.1 修改前端 WebSocket message handler

在已有 `useChatSocket` 之类 hook 中，按 `payload.kind` 分发到不同组件：

```tsx
switch (msg.kind) {
  case "note":     return <NoteBubble text={msg.content} />;
  case "program":  return <PlanPanel json={msg.content} />;
  case "fallback": return <FallbackBanner text={msg.content} />;
  default:         return <MessageBubble msg={msg} />;
}
```

### 13.2 新建组件

**`frontend/src/components/NoteBubble.tsx`** — 灰底居中小气泡，前缀 `📝`。

**`frontend/src/components/PlanPanel.tsx`** — 可折叠面板，标题"📋 执行计划"，展开显示格式化 JSON（用 `react-json-view` 或裸 `<pre>`）。

**`frontend/src/components/FallbackBanner.tsx`** — 顶部黄色提示条。

---

## 14. 联调 Checklist

合并前所有项必须为 ✅：

- [ ] `pytest backend/tests -v` 全绿
- [ ] `AGENTHUB_USE_AHIR=false` 启动，群聊行为与改动前完全一致
- [ ] `AGENTHUB_USE_AHIR=true` 启动，Smoke 5/5 跑通（或降级率 ≤ 40%）
- [ ] Orchestrator 输出可在浏览器 NetTab 看到 JSON 格式（即使前端组件未做）
- [ ] 故意把 Orchestrator prompt 改坏，确认降级路径被触发且写入 `kind=fallback`
- [ ] DB 里有 `kind` 为 `message` / `note` / `program` / `fallback` 的行
- [ ] 关闭 flag 后重启，旧 session 仍能继续聊（向后兼容）

---

## 15. 失败排查手册

| 现象 | 排查点 |
|------|--------|
| `Program.model_validate` 报 discriminator 错 | 确认 `model_rebuild()` 都调用了 |
| 群聊触发后没看到任何消息 | 确认 `_run_group_flow` 被替换，不是只加了新方法 |
| Orchestrator 输出非 JSON | `parse_program_json` 会兜底；持续失败 → 降低 Orchestrator 模型温度或更换 provider |
| `kind` 字段 KeyError | 老 DB 缺列；删 `agenthub.db` 重启自动建 |
| 单测找不到 `backend.services` | 确认 `pytest.ini` 的 `pythonpath = ..` |
| PAR 没并发跑 | 检查 `_exec_par` 用的是 `asyncio.gather` 不是 for 循环 |
| 前端不显示 NOTE | 老前端按 `kind=message` 渲染也能看见（fallback），不影响功能 |

---

## 16. 后续工作（不在本 PR 范围）

1. Slot 级 `CALL` 缓存（语义 cache）
2. PAR 嵌套 + 显式 SYNC 指令
3. 指令级 trace（每条耗时/token 写 `ahir_trace` 表）
4. Orchestrator 微调（用 trace 数据 SFT）
5. AHIR 反编译为自然语言"调度过程"

---

## 附录 A — 全部新增/修改文件清单

```
backend/
├── services/ahir/__init__.py            [新建]
├── services/ahir/schema.py              [新建]
├── services/ahir/validator.py           [新建]
├── services/ahir/compat.py              [新建]
├── services/ahir/interpreter.py         [新建]
├── services/dispatcher.py               [改]
├── agents/registry.py                   [改: Orchestrator system_prompt]
├── models.py                            [改: ChatMessage.kind]
├── database.py                          [改: init_db ALTER TABLE]
├── schemas.py                           [改: serialize_message 加 kind]
├── pytest.ini                           [新建]
├── tests/__init__.py                    [新建]
├── tests/test_ahir_schema.py            [新建]
├── tests/test_ahir_validator.py         [新建]
├── tests/test_ahir_compat.py            [新建]
├── tests/test_ahir_interpreter.py       [新建]
├── scripts/__init__.py                  [新建]
└── scripts/ahir_smoke.py                [新建]

frontend/src/components/
├── NoteBubble.tsx                       [新建, P1]
├── PlanPanel.tsx                        [新建, P1]
└── FallbackBanner.tsx                   [新建, P1]
```

---

*文档结束。按 T1 → T12 顺序执行，每完成一个任务跑对应 §的验证命令。*

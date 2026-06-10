# AgentHub PM 调度器 — Codex 改造任务书

> **读者**：编码 agent（Codex / Claude Code）
> **设计依据**：`docs/SCHEDULER_PM_DESIGN.md`（先读它，本文档只讲"怎么做"）
> **当前状态**：历史实施任务书，记录 PM 调度器从 legacy 链式调度改造到 TaskPlan/Verdict 闭环的拆分计划；当前代码已实现于 `backend/services/pm/` 并由 `backend/services/dispatcher.py` 接入。
> **目标**：在当前 master（legacy 链式调度）基础上**新建** **PM 调度器**（TaskPlan + Verdict + PM 在环执行器）
> **方法论**：每个 PR 独立可合并、自带测试；契约先冻结，之后测试轨与功能轨并行；每个 PR 只需局部上下文。

> ⚠️ **基线说明（务必先读）**：master 上**没有** AHIR/ISA 调度器，也没有它的任何基建。
> `kind` 字段、`broadcast_note/synthetic`、`compat.py`、fallback 框架等**都需要在本次新建**（见 §0.4）。
> master 现状（已按 `git show HEAD:` 核验）：`dispatcher._run_group_flow` 是 **@提及路由 + Orchestrator + 按本群成员链式**，
> Orchestrator 是原版中文协调 prompt。**provider 已切换为 vLLM**（registry.py `provider="vllm"`），
> 因此 PR5 可走 vLLM `guided_json` 强约束输出。本次工作不删除/重写任何"AHIR 遗留"——因为它根本不存在。

---

## 0. 全局约定（所有 PR 通用）

### 0.1 两条贯穿全程的原则

**原则 A — 上下文边界（见设计 §5.1）**
- worker（被派活 agent）只拿：`goal` + 本任务 `title`/`done_when` + **直接依赖**任务产出
- 只有 Orchestrator 持有全局：完整历史、整张 plan、所有产出、轮次状态
- 任何 PR 都不得让 worker prompt 注入完整 plan / 全量历史 / 兄弟任务

**原则 B — 测试与功能并行**
- 契约（schema、公共方法签名）在 PR0 冻结
- 之后每个 PR 内部分两轨：**功能轨**（实现）+ **测试轨**（按契约写表驱动测试），两轨只共享契约，可由两个 agent 并行推进，在接口处汇合
- 每个功能都必须有对应测试才算完成

### 0.2 严禁事项（DO NOT）

1. ❌ 不动 `_run_single_flow`（单聊路径）
2. ❌ 不引入 alembic — 迁移走 `database.py:init_db` 的 `ALTER TABLE` 模式
3. ❌ 不改 `call_llm_stream` 签名 — worker 调用一律复用 `_stream_agent_reply`
4. ❌ 不删 `_run_group_flow_legacy` 与 `LEGACY_ORCHESTRATOR_SYSTEM_PROMPT` — 降级路径要用
5. ❌ 不让 worker prompt 含完整 plan / 全量历史（违反原则 A）
6. ❌ Orchestrator/Verdict 输出不得含 markdown 围栏或 JSON 外文字
7. ❌ PM 在环循环必须有 `MAX_ROUNDS` 护栏，禁止无界循环
8. ❌ 未跑通该 PR 的"验证"小节前不得标记完成

### 0.3 环境与命令

```
工作目录: D:/MyProject/agenthub
venv:     backend/.venv/Scripts/python.exe   (Windows)
测试:     backend/.venv/Scripts/python.exe -m pytest backend/tests -v
```

技术栈：Python 3.12 / FastAPI 0.115 / SQLAlchemy 2.0 异步 / pydantic 2.9 / SQLite(aiosqlite)。

### 0.4 master 现状：哪些可复用、哪些要新建

| 组件 | master 上是否存在 | 本次动作 |
|------|------------------|---------|
| `_stream_agent_reply` | ✅ 存在 | **复用**（worker 调用唯一入口） |
| `_run_group_flow`（@提及路由 + Orchestrator + 按本群成员链式） | ✅ 存在 | **改名** `_run_group_flow_legacy`，保留为降级路径 |
| `_group_member_names` / `_mentioned_member_names` / `_resolve_agent` | ✅ 存在 | **复用**（@提及路由与成员解析） |
| Orchestrator 原版中文 prompt（**provider=vllm**，已切换） | ✅ 存在 | **抽取**为 `LEGACY_ORCHESTRATOR_SYSTEM_PROMPT` 常量（降级用） |
| `avatar_for_sender` / `serialize_message`（schemas.py） | ✅ 存在 | **复用** |
| `parse_agent_output` / `content_with_artifact_context`（artifacts.py） | ✅ 存在 | **复用** |

> **两点 master 事实，必须在 PR4 处理：**
> 1. **@提及优先**：master 在群聊里支持"用户 @ 某成员 → 只让被 @ 的回复"。PM 流程要保留这个语义——
>    检测到 @提及时**跳过 PM 规划**，直接路由给被提及成员（复用 `_mentioned_member_names`）。只有无 @提及时才进 PM 编译。
> 2. **Orchestrator provider=vLLM（已切换）**：PR5 的 guided generation 走 vLLM `extra_body={"guided_json": schema}`，
>    可拿到近 100% 合法 JSON——这是把"调度失败率"压到接近 0 的关键。与设计 §9 一致。
| `ChatMessage.kind` 字段 + migration | ❌ 不存在 | **新建·PR0**（取值 `message`/`note`/`task_plan`/`verdict`/`fallback`） |
| `broadcast_note` / `broadcast_synthetic` | ❌ 不存在 | **新建·PR0**（dispatcher 上的轻量广播方法） |
| `compat.py`（JSON 容错解析） | ❌ 不存在 | **新建·PR0**（`parse_plan_json` / `parse_verdict_json`，~40 行） |
| fallback 降级框架 | ❌ 不存在 | **新建·PR4**（`_run_group_flow` 里 try/except + `kind=fallback`） |
| `AGENTHUB_USE_PM_SCHEDULER` flag | ❌ 不存在 | **新建·PR0** |
| PM `schema.py` / `validator.py` / `executor.py` / `scheduler.py` | ❌ 不存在 | **新建·PR0–PR3** |
| PM Orchestrator prompt | ❌ 不存在 | **新建·PR4**：`backend/services/pm/prompts/task_graph.py` + `router.py`，由 `dispatcher.py` 注入 |

> 全部新建代码放 `backend/services/pm/`。**没有 `ahir/` 目录**，无需迁移或删除任何旧调度代码。
> PM prompt 的唯一规范来源是 `backend/services/pm/prompts/`，由 `dispatcher.py` 在调用 Orchestrator 时注入。`backend/agents/registry.py` 只保留 `LEGACY_ORCHESTRATOR_SYSTEM_PROMPT` 供降级路径使用，不再保存 PM prompt。
> 唯一要"改"的既有文件：`dispatcher.py`（加方法+接入）、`models.py`+`database.py`（kind/task_id 字段）、`schemas.py`（kind/task_id 入 payload）、`openai_adapter.py`（PR5 guided）。

---

## 1. PR 依赖图与并行地图

```
PR0 契约&脚手架 (schema + flag)  ← 必须最先，冻结契约
   │
   ├──────────────┬───────────────┬──────────────────┐
   ▼              ▼               ▼                  ▼
PR1 校验器      PR5 guided gen   PR6 前端(契约就绪即可起)   (各 PR 内部: 功能轨 ∥ 测试轨)
   │
   ▼
PR2 任务图执行器 (无 PM 循环, 含上下文隔离)
   │
   ▼
PR3 PM 在环复盘循环 (+MAX_ROUNDS +Verdict)
   │
   ▼
PR4 dispatcher 接入 + PM prompt + single 快路径&NOTE + flag 派发
   │
   ▼
PR7 文档收尾 (标注取代关系 / 更新 README)
```

**并行机会**：
- PR0 合并后：**PR1 / PR5 / PR6 可同时开工**（只依赖契约）
- PR2→PR3→PR4 是关键链（串行）
- 每个 PR 内：测试轨与功能轨并行（原则 B）

**关键路径**：PR0 → PR2 → PR3 → PR4（其余挂在旁边）。

---

## 2. PR0 — 契约与基建脚手架

> **角色**：本 PR 持有"全局视野"，冻结所有下游依赖的契约**并补齐 master 缺失的基建**。其余 PR 只需 import 本 PR 的产物。

### 2.1 范围
- 新建 `backend/services/pm/schema.py`：`TaskPlan` / `Task` / `Verdict`
- 新建 `backend/services/pm/flags.py`：`AGENTHUB_USE_PM_SCHEDULER` + `MAX_ROUNDS`
- 新建 `backend/services/pm/compat.py`：`parse_plan_json` / `parse_verdict_json`（容错解析 LLM 输出）
- **基建（master 缺失，本 PR 补齐）**：
  - `models.py`：`ChatMessage.kind`（默认 `"message"`，向后兼容旧行）
  - `database.py:init_db`：`ALTER TABLE messages ADD COLUMN kind ...`（PRAGMA 守卫，幂等）
  - `schemas.py:serialize_message`：payload 始终带 `kind` 字段
  - `dispatcher.py`：新增 `broadcast_note(...)` 与 `broadcast_synthetic(..., kind=...)` 两个轻量广播方法（复用既有 `_broadcast` / `serialize_message`）
- PR0 不接入调度主流程；当前运行默认启用 PM，显式 `AGENTHUB_USE_PM_SCHEDULER=false` 仍保留 legacy 行为。

> 说明：把 `broadcast_*` / `kind` / `compat` 放 PR0，是因为 PR2/PR3/PR4 都要 import 它们。PR0 一旦合并，下游 PR 才能真正并行。

### 2.2 功能轨：schema.py

```python
"""PM scheduler contracts: TaskPlan (派工单) and Verdict (复盘结论)."""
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


class TaskPlan(_Base):
    version: Literal[1]
    strategy: Strategy
    goal: str = Field(min_length=1, max_length=300)
    tasks: list[Task] = Field(min_length=1, max_length=6)


class Verdict(_Base):
    verdict: Literal["done", "rework"]
    tasks: list[Task] = Field(default_factory=list, max_length=6)
```

> 注：`single` 时 `tasks` 必含 1 项的约束，放到 PR1 校验器（语义校验），不放 schema（结构校验）。

### 2.3 功能轨：flag

新建 `backend/services/pm/flags.py`：
```python
import os
USE_PM_SCHEDULER = os.getenv("AGENTHUB_USE_PM_SCHEDULER", "false").lower() in {"1", "true", "yes"}
MAX_ROUNDS = int(os.getenv("AGENTHUB_PM_MAX_ROUNDS", "3"))
```

### 2.4 测试轨（与功能轨并行写）

`backend/tests/test_pm_schema.py`：
- `test_minimal_plan`：single + 1 task 通过
- `test_plan_multi_task`：plan + 3 task 通过
- `test_reject_bad_task_id`：`id="x1"` 被拒
- `test_reject_too_many_tasks`：7 个 task 被拒
- `test_verdict_done` / `test_verdict_rework_with_tasks`
- `test_reject_extra_field`：多余字段被拒（`extra="forbid"`）

`backend/tests/test_pm_compat.py`：
- `test_parse_clean_plan` / `test_parse_fenced_plan`（去 ```json 围栏）
- `test_parse_garbage_raises`
- `test_parse_verdict`

`backend/tests/test_pm_plumbing.py`（基建）：
- `test_kind_migration`：`init_db` 后 `PRAGMA table_info(messages)` 含 `kind`
- `test_serialize_includes_kind`：`serialize_message` payload 含 `kind`
- `test_broadcast_note_persists`：`broadcast_note` 落库 `kind="note"` 并广播

### 2.5 验证 / 完成判据
```
pytest backend/tests/test_pm_schema.py -v   # 全绿
python -c "from backend.services.pm.schema import TaskPlan, Verdict; print('ok')"
```

---

## 3. PR1 — 校验器（依赖 PR0）

> **局部上下文**：只需 `schema.py` 契约 + 本节规则。无需了解执行器/dispatcher。

### 3.1 范围
新建 `backend/services/pm/validator.py`，实现两条规则 + single 约束 + Verdict 校验。

### 3.2 功能轨
```python
class ValidationError(Exception): ...

def validate_plan(plan: TaskPlan, available_agents: set[str]) -> None:
    # 规则0: single 时 tasks 恰好 1 个
    # 规则1: 每个 task.assignee ∈ available_agents
    # 规则2: depends_on 引用的 id 必须存在；整图无环 (DAG, 用 Kahn 或 DFS 检测)
    ...

def validate_verdict(verdict: Verdict, available_agents: set[str]) -> None:
    # verdict=="rework" 时 tasks 非空，且每个 task 同样满足规则1+规则2
    # verdict=="done" 时 tasks 必须为空
    ...
```

### 3.3 测试轨：`backend/tests/test_pm_validator.py`（并行）
- `test_happy_path_plan`
- `test_single_must_have_one_task`：single + 2 task → 拒
- `test_unknown_assignee` → 拒（match "未知"）
- `test_missing_dependency`：depends_on 引用不存在 id → 拒
- `test_cycle_detected`：t1→t2→t1 → 拒（match "环"）
- `test_verdict_rework_requires_tasks`
- `test_verdict_done_forbids_tasks`

### 3.4 验证
```
pytest backend/tests/test_pm_validator.py -v
```

---

## 4. PR2 — 任务图执行器（依赖 PR0+PR1）

> **局部上下文**：schema + validator 契约 + `dispatcher._stream_agent_reply` 签名 + `broadcast_*` 签名。**这里落地原则 A（上下文隔离）。**

### 4.1 范围
新建 `backend/services/pm/executor.py`：**单轮** DAG 执行（PM 循环留 PR3）。

### 4.2 功能轨要点

```python
class PMRuntimeError(Exception): ...

class TaskStatus(str, Enum):
    OK = "ok"          # worker 正常产出
    FAILED = "failed"  # worker 调用抛错 / 明确无法完成
    BLOCKED = "blocked" # 依赖失败 → 跳过未执行

@dataclass
class TaskResult:
    task_id: str
    assignee: str
    status: TaskStatus
    content: str
    artifact: dict | None
    deployment: dict | None
    error: str | None = None

class TaskGraphExecutor:
    def __init__(self, dispatcher, session, session_factory, goal, history):
        # session_factory: 用于并行分支各取独立 AsyncSession（AsyncSession 非协程安全）
        ...

    async def run_once(self, tasks: list[Task]) -> dict[str, TaskResult]:
        # 1. 拓扑分层 (depends_on)
        # 2. 逐层执行；同层任务并发: asyncio.gather, 每个分支独立 session
        # 3. 依赖门控：执行前查 depends_on 的结果；有 failed/blocked
        #    → 本任务记 TaskResult(status=BLOCKED)，跳过 worker 调用，发 NOTE
        # 4. 逐任务错误隔离：worker 调用包 try/except；
        #    成功 → status=OK；抛错 → status=FAILED + error，**不中断整轮**
        # 5. 每个任务结束即广播状态（OK 走正常气泡；FAILED/BLOCKED 发 NOTE）
        # 6. 收集 TaskResult（含 status），返回 {task_id: TaskResult}
        ...
```

> **关键：错误隔离 vs 整体降级。** 单个 worker 抛错只记 `status=FAILED`，整轮继续跑，把"哪成功哪失败"的全貌交给 PR3 的 PM 复盘去消化。fallback（降级 legacy）只保留给"plan 编译/校验失败"这种根本起不来的情况，**不因单任务失败而整体降级**。

**上下文隔离实现（关键，原则 A）** — `_build_worker_prompt(task, goal, dep_results)`：
```python
messages = [
  {"role": "system", "content":
     f"你的角色见你自身设定。你被项目经理调度执行一个子任务，"
     f"只需完成它，无需了解项目全貌。"},
  {"role": "user", "content":
     f"[总目标] {goal}\n[你的任务] {task.title}\n[交付标准] {task.done_when}"},
]
# 仅注入 task.depends_on 对应的产出，不是全部任务
for dep_id in task.depends_on:
    r = dep_results[dep_id]
    messages.append({"role": "user",
        "content": f"[输入·来自 {r.assignee}]\n{r.content}", "sender": r.assignee})
messages.append({"role": "user", "content": "请基于以上完成你的任务，直接输出结果。"})
# ⚠️ 不得注入: 完整 plan / 全量 history / 非依赖任务的产出
```

**并发安全**：每个并行分支 `async with session_factory() as branch_db:` 用独立 session 调用，避免 AHIR 版 `_call_lock` 把并发打没的问题（见设计 §5 / 上一版 code review）。共享的 `dict[str, TaskResult]` 写入用 `asyncio.Lock` 保护。

### 4.3 测试轨：`backend/tests/test_pm_executor.py`（并行，mock dispatcher）
- `test_single_node`：1 task → 1 次 `_stream_agent_reply`
- `test_dependency_order`：t2 依赖 t1 → t1 先于 t2 执行（用时间戳/调用序断言）
- `test_parallel_layer`：t1、t2 无依赖 → **并发**（时序断言：两者几乎同时开始，差 < 50ms）
- `test_worker_context_isolation`：**核心**。构造 t2 依赖 t1，断言喂给 t2 的 prompt **包含** t1 产出、**不包含**完整 plan/其他任务/全量历史
- `test_dep_output_injected`：t1 产出文本出现在 t2 的 prompt
- `test_task_failure_isolated`：让 t1 的 worker 调用抛错 → t1 `status=FAILED`，**整轮不中断**，同层其他任务照常完成
- `test_blocked_on_failed_dep`：t1 FAILED，t2 依赖 t1 → t2 `status=BLOCKED` 且**未调用** worker（断言 `_stream_agent_reply` 未对 t2 触发）
- `test_status_broadcast`：FAILED/BLOCKED 任务触发 `broadcast_note`

### 4.4 验证
```
pytest backend/tests/test_pm_executor.py -v
```

---

## 5. PR3 — PM 在环复盘循环（依赖 PR2）

> **局部上下文**：PR2 的 `TaskGraphExecutor` + `Verdict` 契约 + `flags.MAX_ROUNDS`。

### 5.1 范围
在 executor 上加外层 PM 复盘循环。

### 5.2 功能轨
```python
class PMScheduler:
    async def run(self, plan: TaskPlan) -> None:
        round_no = 0
        all_results: dict[str, TaskResult] = {}
        pending = plan.tasks
        while True:
            round_no += 1
            if round_no > MAX_ROUNDS:
                await self._note(f"已达最大轮次 {MAX_ROUNDS}，提交当前结果。")
                break
            results = await self.executor.run_once(pending)
            all_results.update(results)
            verdict = await self._ask_pm_review(plan.goal, all_results)  # 调 Orchestrator(复盘)
            if verdict is None or verdict.verdict == "done":   # 解析失败按 done 保守收工
                break
            validate_verdict(verdict, self.available_agents)
            await self._note(f"第 {round_no} 轮返工：{len(verdict.tasks)} 个新任务")
            pending = verdict.tasks
```

`_ask_pm_review`：把 `goal + 各任务的 status + 产出` 回喂 Orchestrator（**这是 Orchestrator 持有全局上下文、做"执行分析"的体现**），解析 `Verdict`。复盘 prompt 要点：

```
下面是本轮各任务的执行状态与产出：
- t1 [ok] 来自 BugWe：<产出摘要>
- t2 [failed] 来自 Codex：<error 摘要>
- t3 [blocked] （依赖 t2 失败，未执行）
判断：目标是否达成？哪些任务需返工或改派？
只输出 Verdict JSON：{"verdict":"done"|"rework","tasks":[...]}
```

PM 可只对 `failed`/`blocked` 任务返工，或把失败任务**改派**给更合适的 agent。解析失败 → 按 `done` 保守收工（见 §0/§14）。

### 5.3 测试轨：`backend/tests/test_pm_loop.py`（并行）
- `test_done_stops`：首轮 verdict=done → 只跑 1 轮
- `test_rework_adds_round`：verdict=rework → 跑第 2 轮，新任务被执行
- `test_failed_task_triggers_rework`：某任务 `status=FAILED` → 复盘 prompt 含其 failed 状态，PM 返工/改派后第 2 轮重跑该任务
- `test_review_sees_status`：断言喂给 PM 复盘的文本包含各任务的 `ok/failed/blocked` 状态
- `test_max_rounds_guard`：PM 永远 rework → 在 MAX_ROUNDS 停，发护栏 NOTE
- `test_verdict_parse_fail_is_conservative`：复盘解析失败 → 按 done 收工，不返工

### 5.4 验证
```
pytest backend/tests/test_pm_loop.py -v
```

---

## 6. PR4 — dispatcher 接入 + PM prompt + single 快路径（依赖 PR0–3）

> **局部上下文**：PR2/PR3 公共类 + `dispatcher` 现有方法 + `registry`。

### 6.1 范围
- `dispatcher.py`：新增 `_run_group_flow_pm`，flag 派发（`USE_PM_SCHEDULER` → PM；否则 legacy）
- `single` 快路径：发 NOTE 旁白 → 调单 agent；`plan` → `PMScheduler.run`
- PM prompt 从 `backend/services/pm/prompts/` 注入 Orchestrator：`task_graph.py` 负责拆 DAG，`router.py` 负责按群成员 tags 派活；`registry.py` 不保存 PM prompt
- 解析/校验失败 → 复用现有 fallback 降级 legacy

### 6.2 功能轨要点
```python
async def _run_group_flow(self, session, history, user_content, db):
    if not USE_PM_SCHEDULER:
        return await self._run_group_flow_legacy(...)
    try:
        await self._run_group_flow_pm(session, history, user_content, db)
    except (ValidationError, PMRuntimeError, ValueError) as e:
        await self.broadcast_synthetic(..., content=f"调度器降级: {e}", kind="fallback")
        await self._run_group_flow_legacy(...)

async def _run_group_flow_pm(self, session, history, user_content, db):
    # 0. @提及优先（保留 master 语义）：用户 @ 了具体成员 → 跳过 PM 规划，
    #    直接走 legacy 的提及路由（复用 _mentioned_member_names）。仅无 @提及时才进 PM。
    # 1. 调 Orchestrator 拿 TaskPlan
    # 2. parse_plan_json + validate_plan
    # 3. broadcast_synthetic(kind="task_plan", content=plan json)
    # 4. if plan.strategy == single:
    #      broadcast_note(f"PM 决定：直接由 {assignee} 处理")   # 已选: single 显示 NOTE
    #      _stream_agent_reply(assignee, 局部 prompt)          # 走执行器单节点亦可
    #    else:
    #      PMScheduler(...).run(plan)
```

### 6.3 测试轨：`backend/tests/test_pm_integration.py`（并行，mock LLM 层）
- `test_flag_off_uses_legacy`：`USE_PM_SCHEDULER=false` → 走 legacy
- `test_single_emits_note_then_one_agent`：single → 先 NOTE 再 1 个 agent，且 agent prompt 不含完整 plan
- `test_plan_runs_scheduler`：plan → 进 PMScheduler
- `test_mention_bypasses_pm`：用户 @某成员 → 跳过 PM 规划，直接路由被提及成员（保留 master 语义）
- `test_parse_failure_falls_back`：Orchestrator 输出垃圾 → fallback + legacy

### 6.4 验证
```
pytest backend/tests -v                       # 全套绿
# 手动: 默认走 PM；显式关闭时行为同改前
uvicorn backend.main:app --port 8000
AGENTHUB_USE_PM_SCHEDULER=false uvicorn backend.main:app --port 8000
```

---

## 7. PR5 — Guided generation（P1，PR0 后可并行）

> **局部上下文**：adapter + schema。与后端主链解耦。

### 7.1 范围
Orchestrator（provider=**vLLM**）的两处调用——plan 编译 与 verdict 复盘——走 vLLM 结构化输出：
- plan：`extra_body={"guided_json": TaskPlan.model_json_schema()}`
- verdict：`extra_body={"guided_json": Verdict.model_json_schema()}`

实现要求：
- 仅当 provider 为 vLLM（或显式支持 guided_json）时附加该参数；其他 provider 自动跳过。
- 即便启用了 guided_json，**仍保留 §0 的 compat 容错解析**作为第二道防线（vLLM 版本/配置差异时不至于崩）。
- guided generation 是增强项，任何 provider 不支持都必须优雅退化到 compat 解析，不得报错或阻断主流程。

> 收益：vLLM guided_json 让 Orchestrator 输出近 100% 合法 JSON，是把调度失败率压到接近 0 的核心手段。

### 7.2 测试轨
- `test_guided_param_passed_for_plan`：断言调用 adapter 时带上了 guided_json schema
- `test_guided_param_passed_for_verdict`

### 7.3 验证
```
pytest backend/tests/test_pm_guided.py -v
```

---

## 8. PR6 — 前端可视化（P1，契约就绪即可并行）

> **局部上下文**：WS payload 的 `kind` 契约（`task_plan`/`verdict`/`note`/`fallback`）。纯前端，独立 context。

### 8.1 范围
按 `payload.kind` 分发渲染：
- `task_plan` → 折叠面板"📋 派工单"（渲染 DAG/任务列表 + assignee + done_when + **每个任务的状态徽章 ok/failed/blocked**）
- `note` → 灰色旁白气泡（含 single 决策、返工轮次、**任务失败/受阻**提示）
- `fallback` → 顶部黄条
- 其余 → 普通消息

### 8.2 验证
前端本地起，群聊触发 PM 流程，肉眼确认派工单面板 + 旁白 + 进度渲染正常。

---

## 9. PR7 — 文档收尾

- 在 `README` / 相关文档标注：群聊调度由 `SCHEDULER_PM_DESIGN.md` + 本任务书定义
- 确认仓库内无历史 ISA 调度器目录、无旧 ISA feature flag 引用（master 本就没有，此步仅做最终核查）
- `AGENTHUB_USE_PM_SCHEDULER` 默认启用 PM；需要 legacy 时显式设为 `false`

---

## 10. 全局联调 Checklist（PR4 合并前）

- [ ] `pytest backend/tests -v` 全绿（schema/validator/executor/loop/integration）
- [ ] `USE_PM_SCHEDULER=false` 群聊行为与改前一致（legacy 完好）
- [ ] `USE_PM_SCHEDULER=true` single 问候 → 仅 1 NOTE + 1 agent
- [ ] plan 任务 → 派工单广播 + 任务按依赖执行 + 无依赖任务并发
- [ ] **worker prompt 经断言确认不含完整 plan / 全量历史 / 兄弟任务**（原则 A）
- [ ] PM 持续 rework → 在 `MAX_ROUNDS` 停且有护栏 NOTE
- [ ] **单个 worker 抛错 → 该任务 `status=FAILED`，整轮不中断，PM 复盘见状态并返工/改派（不整体降级）**
- [ ] **依赖失败的任务 → `status=BLOCKED` 跳过，不拿垃圾输入硬跑**
- [ ] Orchestrator 输出垃圾（plan 编译/校验失败）→ 降级 legacy 且写 `kind=fallback`

---

## 11. 每个 PR 的"完成定义"（DoD）

一个 PR 视为完成，当且仅当：
1. 功能轨实现 + 测试轨用例**都在该 PR 内**，且测试全绿
2. 不违反 §0.2 任一 DO NOT
3. 该 PR 的"验证"小节命令通过
4. 仅依赖其上游 PR 的**契约**，不偷看下游

---

## 附录 A — 新增/修改文件清单

```
backend/services/pm/__init__.py        [新建]
backend/services/pm/schema.py          [新建·PR0]
backend/services/pm/flags.py           [新建·PR0]
backend/services/pm/validator.py       [新建·PR1]
backend/services/pm/executor.py        [新建·PR2]
backend/services/pm/scheduler.py       [新建·PR3]  (PMScheduler 在环循环)
backend/services/pm/compat.py          [新建·PR0]
backend/models.py                      [改·PR0: ChatMessage.kind 字段]
backend/database.py                    [改·PR0: init_db ALTER TABLE kind]
backend/schemas.py                     [改·PR0: serialize_message 带 kind]
backend/services/dispatcher.py         [改·PR0: broadcast_note/synthetic; 改·PR4: 接入+派发]
backend/agents/registry.py             [改·PR4: PM system_prompt + 抽 LEGACY 常量]
backend/adapters/openai_adapter.py     [改·PR5: guided generation]

backend/tests/test_pm_schema.py        [新建·PR0]
backend/tests/test_pm_validator.py     [新建·PR1]
backend/tests/test_pm_executor.py      [新建·PR2]
backend/tests/test_pm_loop.py          [新建·PR3]
backend/tests/test_pm_integration.py   [新建·PR4]
backend/tests/test_pm_guided.py        [新建·PR5]

frontend/src/components/TaskPlanPanel.tsx   [新建·PR6]
frontend/src/components/NoteBubble.tsx      [新建/复用·PR6]
frontend/src/components/FallbackBanner.tsx  [新建·PR6]
```

> 注：无历史 ISA 调度器目录 —— master 上不存在该目录，本次不涉及任何源码删除。

---

*执行顺序：PR0 → (PR1 ∥ PR5 ∥ PR6 起步) → PR2 → PR3 → PR4 → PR7。每个 PR 内功能轨与测试轨并行。*

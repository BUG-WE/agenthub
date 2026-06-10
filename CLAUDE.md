# CLAUDE.md — AgentHub AI 协作规则与项目指南

> 本文件是 AI 编码助手（Claude Code / Cursor / Codex）在本仓库工作的**规则文件 + 上手指南**。
> 配套：`.cursorrules`（精简规则）、`docs/PROMPT_LIBRARY.md`（提示词库）、`docs/AI_COLLAB_LOG.md`（AI 协作开发记录）。

---

## 1. 项目是什么

**AgentHub** —— 以 IM（即时通讯）聊天为核心交互范式的**多 Agent 协作平台**。用户像用飞书/Slack 一样，通过单聊、群聊 @、对话创建网页/代码/Workflow 等产物。核心是一个**项目经理式调度器（Orchestrator）**，在群聊里把复杂需求拆解、派给不同专长的 Agent、并行执行、汇总收口。

权威需求见 `docs/project_require.md`。调度器设计见 `docs/SCHEDULER_PM_DESIGN.md`。

---

## 2. 技术栈与结构

| 层 | 技术 | 关键位置 |
|----|------|---------|
| 后端 | FastAPI + SQLAlchemy 2.x async + aiosqlite | `backend/` |
| 前端 | React + Vite + TailwindCSS + lucide-react | `frontend/src/` |
| 实时通信 | WebSocket | `backend/routers/chat.py` |
| 数据 | SQLite (`agenthub.db`) | `backend/models.py` `backend/database.py` |

```
backend/
  main.py                 FastAPI app
  models.py               ChatSession / ChatMessage / CustomAgent / AppSetting
  database.py             引擎 + init_db()（迁移走这里，无 alembic）
  schemas.py              serialize_message 等
  agents/registry.py      内置 Agent 元数据 + LEGACY prompt 常量
  adapters/openai_adapter.py   统一 LLM 适配层（vllm/anthropic/openai/claude_code/codex_cli/qwen/gemini_cli）
  services/
    dispatcher.py         调度入口（单聊/群聊/PM 流程接入、流式广播）
    artifacts.py          产物解析（code/html/diff/部署）
    pm/                   ★ PM 调度器
      schema.py           TaskGraph / TaskPlan / Task / Verdict（pydantic 契约）
      validator.py        静态校验（assignee 存在 + DAG 无环）
      executor.py         任务图执行器（拓扑分层 + 并行 + 执行状态闭环 + worker 局部上下文）
      scheduler.py        PM 在环复盘循环（MAX_ROUNDS + Verdict + rework）
      compat.py           LLM 输出容错解析
      flags.py            AGENTHUB_USE_PM_SCHEDULER / AGENTHUB_PM_MAX_ROUNDS
      prompts/
        task_graph.py     第 1 段：编译 TaskGraph（只定结构，不派人）
        router.py         第 2 段：按标签把步骤派给群成员（TaskPlan）
  routers/                chat / sessions / agents / uploads
frontend/src/components/
  ChatPanel.jsx           主聊天列 + 侧栏装配
  MessageBubble.jsx       消息气泡（头像、折叠、产物卡、reasoning）
  SchedulerSidebar.jsx    右侧任务面板（进度列表 + SVG DAG + 跳转）
  AgentEditorModal.jsx    自建/编辑 Agent
  artifacts/ArtifactDrawer.jsx  产物全屏抽屉（fixed 滑入）
```

---

## 3. 常用命令

```bash
# 后端（开发）
cd backend && pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# 前端（开发，vite 默认 3000）
cd frontend && npm install && npm run dev

# 后端测试（务必用 venv 的 python）
backend/.venv/Scripts/python.exe -m pytest backend/tests -v   # Windows

# 前端构建校验
cd frontend && npm run build
```

环境变量：
- `AGENTHUB_USE_PM_SCHEDULER=true` 启用 PM 调度器（默认 false → legacy 链式）
- `AGENTHUB_PM_MAX_ROUNDS=3` PM 在环最大轮次

---

## 4. PM 调度器：核心闭环（最重要的部分）

群聊消息 → `dispatcher._run_group_flow` → 若 `USE_PM_SCHEDULER`：

```
1. @提及优先：用户 @ 了成员 → 跳过规划，直接路由（保留 legacy 语义）
2. 编译  build_task_graph_system_prompt  → TaskGraph（结构：strategy/steps/depends_on，不派人）
3. 派人  build_router_system_prompt(profiles) → TaskPlan（按 agent 标签把步骤 assignee 到群成员）
4. 校验  validate_plan（assignee ∈ 群成员 + DAG 无环），失败 → 降级 legacy + kind=fallback
5. 广播  kind=task_plan（侧栏 SchedulerSidebar 渲染 DAG + 实时状态）
6. 执行  PMScheduler.run → TaskGraphExecutor：拓扑分层、同层并行(asyncio.gather)、各分支独立 session
7. 闭环  每任务回报 status(ok/failed/blocked)；PM 复盘(Verdict) 决定 done / rework，MAX_ROUNDS 兜底
```

**两条贯穿原则**：
- **上下文边界**：worker 只拿 `goal + 本任务 + 直接依赖产出`（`build_worker_prompt`）；只有 Orchestrator 持全局。
- **执行状态闭环**：单 worker 失败只记 `failed`、整轮不中断；依赖失败的任务标 `blocked`。

---

## 5. AI 协作硬规则（DO / DON'T）

修改本仓库时**必须遵守**：

1. ❌ 不改 `_run_single_flow`（单聊路径）。
2. ❌ 不引入 alembic —— 数据库迁移走 `database.py:init_db()` 的 `PRAGMA + ALTER TABLE` 幂等模式。
3. ❌ 不改 `call_llm_stream` 签名 —— worker 调用统一走 `_stream_agent_reply`。
4. ❌ 不删 `_run_group_flow_legacy` 与 `LEGACY_ORCHESTRATOR_SYSTEM_PROMPT`（降级路径要用）。
5. ❌ 不让 worker prompt 含完整 plan / 全量历史 / 兄弟任务（违反上下文边界）。
6. ❌ Orchestrator / Router / Verdict 的 LLM 输出**只允许 JSON**，禁止 markdown 围栏或 JSON 外文字。
7. ❌ PM 在环循环必须有 `MAX_ROUNDS` 护栏，禁止无界循环。
8. ✅ React 组件：**所有 Hooks 必须在任何 early return 之前无条件调用**（曾因 `useMemo` 放在 `if(!session) return` 之后导致整页白屏）。
9. ✅ 新增 PM schema 字段时，结构校验放 `schema.py`、语义校验放 `validator.py`。
10. ✅ 改动后跑 `pytest backend/tests`（当前基线 **159 passed**）+ 前端 `npm run build`。
    - 注：`test_pm_plumbing` 的 DB 迁移用例在 `agenthub.db` 被运行实例占用时会 `PermissionError`（Windows 文件锁），关闭后端/预览实例后再跑即可。

---

## 6. 已知坑（Gotchas）

- **流式并发（已优化）**：流式过程中 `_broadcast_message` 只推 WS、**不每 chunk commit**；按 `_STREAM_DB_CHECKPOINT_SECONDS / _STREAM_DB_CHECKPOINT_CHARS` 节流 `_checkpoint_message` 落库，完成才最终 commit。并发 worker 不再抢 SQLite 写锁，并行输出真正交错。改这里时务必保持"流式只广播、按节流 checkpoint"的模式，勿退回 per-chunk commit。
- **两份 PM prompt 曾经发散**：真正生效的是 `services/pm/prompts/`，`registry.PM_ORCHESTRATOR_SYSTEM_PROMPT` 是历史遗留，勿在它上面改 PM 行为。
- **provider**：Orchestrator 用 vLLM 时可走 `extra_body.guided_json` 强约束输出（近 100% 合法 JSON）；其它 provider 退化到 `compat.py` 容错解析。
- **侧面板布局**：`ArtifactDrawer` 与 `SchedulerSidebar` 用 `fixed/absolute + transform` 滑入，**不参与主栏 flex 布局**（否则展开会改聊天列宽 → 长消息 reflow 卡顿）。

---

## 7. 设计文档索引

| 文档 | 内容 |
|------|------|
| `docs/project_require.md` | 权威需求规范（评审 Spec） |
| `docs/SCHEDULER_PM_DESIGN.md` | PM 调度器设计思路（决策树、上下文边界、状态闭环、流程图） |
| `docs/SCHEDULER_PM_TASKBOOK.md` | 调度器分阶段开发任务书（PR 拆分） |
| `docs/PROMPT_LIBRARY.md` | 提示词库（调度三段式 + Codex 任务提示词模板） |
| `docs/AI_COLLAB_LOG.md` | AI 协作开发记录（关键决策与转折） |

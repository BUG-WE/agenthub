# AgentHub 技术架构文档

> 交付物 §4.2。内容均对照当前代码（`backend/` / `frontend/src/`）核验。
> 配套：`docs/PRD.md`（产品）、`docs/SCHEDULER_PM_DESIGN.md`（调度设计）、`CLAUDE.md`（工程规则）。

---

## 1. 系统架构总览

Draw.io 源文件：[tech_system_architecture.drawio](./tech_system_architecture.drawio)

**分层职责**
| 层 | 关键文件 | 职责 |
|----|---------|------|
| 前端 | `frontend/src/components/*` | IM 交互、产物卡、任务面板、流式渲染 |
| 接入 | `routers/chat.py`（WS）+ `sessions/agents/tools/uploads`（REST） | 连接管理、消息收发、CRUD |
| 调度 | `services/dispatcher.py` + `services/pm/` | 单聊/群聊分发、PM 调度闭环 |
| 工具 | `services/tools/{core,builtin}.py` | 工具注册表、权限、执行、调用记录 |
| 适配 | `adapters/openai_adapter.py` | 抹平多 provider 差异，统一流式接口 |
| 数据 | `models.py` + `database.py` | SQLAlchemy async + aiosqlite |

---

## 2. Multi-Agent 调度时序图（群聊 PM 闭环）

Draw.io 源文件：[tech_pm_sequence.drawio](./tech_pm_sequence.drawio)

**两条贯穿设计**
- **上下文边界**：worker 只拿 `goal + 本任务 title/done_when + 直接依赖产出`（`pm/executor.py::build_worker_prompt`）；全局视野仅 Orchestrator 持有。
- **执行状态闭环**：单 worker 失败记 `failed` 不中断整轮；依赖失败标 `blocked`；PM 据 status 决定 `rework`/改派；`MAX_ROUNDS` 护栏防无限循环。

---

## 3. 统一 Adapter 接口

`backend/adapters/openai_adapter.py` 把内置模型端点、OpenAI-compatible 自定义端点和 CLI Agent 抹平为统一的**异步流式生成器**。

### 3.1 Agent 元数据契约（`agents/registry.py::AgentMeta`）
```python
AgentMeta(
    name, avatar, description, tags,        # 身份 + 能力标签
    provider,                               # vllm|openai|openai_compatible|anthropic|qwen|claude_code|codex_cli|gemini_cli
    model, system_prompt,
    api_base, api_key,                      # 自定义 provider 凭据
    enabled, group_chain, custom,
)
```

### 3.2 统一调用接口
```python
# 普通调用（按 model 名解析）
async for chunk in call_llm_stream(messages, model_name): ...

# 按 AgentMeta 调用（带 provider/凭据/guided_json）
async for chunk in call_llm_stream_for_agent(messages, agent_meta): ...
```
- **输入**：标准化 `messages = [{role, content, sender, attachments?}]`。
- **输出**：统一的文本增量流；reasoning 模型的 `<think>` 由上层 `extract_thinking` 分流到 `reasoning` 字段。
- **强约束**：vLLM 经 `extra_body.guided_json=<schema>` 强制合法 JSON（Orchestrator 编译/路由/复盘用）；其它 provider 退化到 `pm/compat.py` 容错解析。
- **工具事件**：执行过程中以 `tool_call_started / tool_call_completed / tool_call_failed` 事件流出，前端 `normalizeToolCallEvent` 渲染。

### 3.3 provider 适配差异（抹平点）
| provider | 适配方式 |
|----------|---------|
| vllm / openai / openai_compatible | OpenAI SDK；vLLM 支持 `guided_json` |
| anthropic | Anthropic SDK，messages 转换 |
| qwen / DashScope | OpenAI 兼容端点 + JSON mode |
| claude_code / codex_cli / gemini_cli | 子进程 CLI，stdout 流式包装 |

---

## 4. WebSocket 状态同步

`backend/routers/chat.py` + `frontend/src/hooks/useWebSocket.js`

- **多 session 订阅**：一条连接订阅多个 session_id，`ConnectionManager.broadcast_session(session_id, payload)` 定向广播。
- **消息类型**：`subscribe` / `message`（含 `reply_to_message_id`）/ `regenerate` / `ping`。
- **心跳**：`ping/pong`（~30s），超时主动关闭。
- **重连**：前端指数退避 + `visibilitychange/online` 即时重连；重连后对缓存 session 增量 `fetchMessages` 对账，避免漏消息。
- **流式广播**：每个 agent 消息边生成边经 `serialize_message` 推送；任务状态变更经 `status_callback` 更新 `kind=task_plan` 消息并重广播 → 侧栏 DAG 实时刷新。
- **流式与持久化解耦（性能关键）**：流式 chunk 只走 `_broadcast_message`（WS 推送，不落库）；DB 写入按 `_STREAM_DB_CHECKPOINT_SECONDS / _STREAM_DB_CHECKPOINT_CHARS` 节流 `_checkpoint_message`，流结束才最终 commit。**避免并发 worker 每 chunk 抢 SQLite 单写锁**，使同层并行任务的输出真正交错（而非视觉串行）。

> 注：早期版本流式每 chunk `commit`，并发 worker 抢写锁导致并行输出视觉串行；现已改为"流式只推 WS + 节流 checkpoint + 完成才落库"。

---

## 5. 数据库设计

SQLite（aiosqlite），无 alembic，迁移走 `database.py::init_db()` 的 `PRAGMA table_info + ALTER TABLE` 幂等模式。

Draw.io 源文件：[tech_database_er.drawio](./tech_database_er.drawio)

**设计要点**
- `MESSAGES.kind` 是 IM 流与调度元信息的分流键：`task_plan`/`fallback` 不进主聊天流（侧栏渲染），`note` 按 `meta.subtype` 渲染 PM 卡片。
- `MESSAGES.artifact` 用 JSON 内联存产物（含 `type=collection` 多产物），避免产物单独建表。
- `CUSTOM_AGENTS.tags` 驱动 PM 路由（标签即映射），`tool_names` 限定该 agent 可用工具子集。
- `TOOL_CALLS` 记录每次工具调用，支撑 `/tools` 用量统计与回放。
- `pinned` 索引支撑"Pin 消息注入上下文锚点"（`dispatcher._compact_pinned_messages`）。

---

## 6. 关键架构决策（答辩要点）

| 决策 | 选择 | 理由 |
|------|------|------|
| 调度抽象 | PM 派工单（自然语言），非 ISA 指令 | 匹配 LLM 训练分布，JSON 稳、可读 |
| 调度可靠性 | 3 段式职责单一 prompt + vLLM guided_json | 解析失败率趋近 0 |
| 是否用 LangGraph | 自建 ~150 行执行器 | 规模小、CLI agent 不吃 LangChain 抽象，ROI 更高 |
| 前端容器 | 聊天流 + 侧边任务面板（非全进聊天流） | 对话归对话、结构化 DAG 归侧栏，复杂任务不压垮 |
| 上下文 | worker 局部 / Orchestrator 全局 | 降跑偏、省 token、解耦 |
| 迁移 | init_db 幂等 ALTER TABLE，无 alembic | 单文件 SQLite，零配置 |

详见 `docs/SCHEDULER_PM_DESIGN.md` 与 `docs/AI_COLLAB_LOG.md`。

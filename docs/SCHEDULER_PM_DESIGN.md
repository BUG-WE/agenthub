# AgentHub PM 式调度器设计思路

> **定位**：设计/思路文档（不是 Codex 任务书）
> **关系**：取代 `SCHEDULER_DEVELOPMENT.md`（AICORE/ISA 版）的调度抽象层。当前实现落地在 `backend/services/pm/`，并由 `dispatcher.py` 接入广播、`kind` 字段和降级框架。
> **一句话**：调度器的角色是**项目经理**——先判断这事要不要拆，再把任务派给最合适的专科 agent。

---

## 1. 背景：为什么从 ISA 转向 PM

之前设计过一版 AICORE/ISA 风格的调度器（`LOAD/PICK/CALL/EMIT` 指令 + slot 寻址）。实测和复盘后发现两个根本问题：

1. **逼 LLM 干它不擅长的事**：输出低级指令编码违背模型训练分布，JSON 输出不稳，频繁降级。
2. **抽象层级太低**：用户和工程师都看不懂 `{"op":"CALL","in":["$req"],"dst":"$ddl"}`。

PM 模型把抽象拉到 LLM 的舒适区：

| 维度 | ISA（编译器） | PM（项目经理） |
|------|--------------|---------------|
| LLM 要输出 | 低级指令 + slot 寻址 | 自然语言任务 + 负责人 |
| 匹配训练分布 | 别扭 | 天然（模型见过海量项目计划） |
| 出错率 | 高 | 低 |
| 上下文传递 | 手动 LOAD/PICK | 引擎自动 |
| 可读性 | 仅工程师 | 用户一眼看懂 |

这是工业界验证过的范式：MetaGPT（角色 SOP）、CrewAI（hierarchical 委派）、AutoGen（GroupChatManager）、LangGraph（supervisor）。

---

## 2. 核心理念：PM 先判断"要不要拆"

借鉴编码 agent（Claude Code 等）的一条硬教训：**对需要连贯上下文的任务，单个强 agent 往往打败一队互相派活的 agent**（参考 Cognition *"Don't Build Multi-Agents"*）。多 agent 的协调本身就是 bug 来源。

所以 PM 的**首要技能不是"拆得多"，而是"判断要不要拆、派给谁"**。

> 大部分用户消息（闲聊、单一问题、简单代码）根本不需要 plan。
> 让这些走"单 agent 快路径"，既提升体验，又从根上消除调度失败——因为没有复杂调度，就没有调度失败。

**这是本设计相比 AICORE 版最重要的可靠性改进。**

---

## 3. 调度决策树

```
用户消息
   │
   ▼
[Orchestrator 作为 PM 判断 strategy]
   │
   ├── strategy = "single"  ──►  直接派给 1 个最匹配的 agent  ──►  结束
   │     (闲聊/单一问题/简单代码，占多数)
   │
   └── strategy = "plan"    ──►  生成任务图  ──►  任务图执行器
         (需要多专长 + 有依赖关系)              (拓扑执行 + 自动传递上下文)
```

`single` 路径不经过任务图机制，等价于"PM 看了一眼说：这个你来就行，老王。"

> **产品呈现（已定）**：即使是 `single`，也先发一条 NOTE 旁白"PM 决定：直接由 X 处理"，再让 X 回复。让用户始终能看到 PM 的判断，调度过程透明。

### 3.1 完整调度流程图

```mermaid
flowchart TD
    A([用户消息 / 群聊]) --> B{USE_PM_SCHEDULER?}
    B -- false --> L[Legacy 链式调度<br/>按注册表顺序全跑]
    B -- true --> C[Orchestrator 作为 PM<br/>编译 TaskPlan<br/>guided_json 锁定输出]

    C --> D{解析 + 校验<br/>assignee 存在 / DAG 无环}
    D -- 失败 --> F[降级: 广播 kind=fallback] --> L
    D -- 通过 --> E[广播派工单<br/>kind=task_plan]

    E --> G{strategy?}

    G -- single --> S1[NOTE: PM 决定 由 X 处理] --> S2[调用单个 agent<br/>局部上下文] --> Z([结束])

    G -- plan --> P0[进入 PM 在环循环 round=0]

    subgraph LOOP[PM 在环复盘循环 · MAX_ROUNDS 护栏]
        direction TB
        P1[round += 1] --> P2{round > MAX_ROUNDS?}
        P2 -- 是 --> P9[NOTE: 达最大轮次<br/>提交当前结果]
        P2 -- 否 --> EXE

        subgraph EXE[任务图执行器 · 单轮]
            direction TB
            T1[拓扑分层 by depends_on] --> T2[逐层执行<br/>同层无依赖任务并发<br/>各分支独立 DB session]
            T2 --> T3[每个 worker 局部上下文:<br/>goal + 本任务 + 直接依赖产出]
        end

        EXE --> R1[PM 复盘<br/>全局上下文:<br/>历史 + plan + 所有产出]
        R1 --> R2{Verdict?}
        R2 -- rework --> R3[追加任务] --> P1
    end

    P0 --> P1
    R2 -- done / 解析失败 --> Z
    P9 --> Z
```

图例要点：
- **绿色路径**（flag=true → 编译 → 校验 → 派工）是 PM 主链；校验失败随时降级 legacy。
- `single` 与 `plan` 在 `strategy` 处分流；`single` 不进循环。
- `LOOP` 是方式 2 的核心：执行器跑完一轮 → PM 复盘 → done 收工 / rework 进下一轮，`MAX_ROUNDS` 兜底。
- **上下文边界**（§5.1）在图中体现：`EXE` 里的 worker 只有局部上下文，`PM 复盘` 节点独占全局上下文。

---

## 4. 数据模型：TaskPlan

比 ISA 简单一个量级——没有 slot、没有 opcode。

```json
{
  "version": 1,
  "strategy": "single | plan",
  "goal": "一句话描述用户到底想要什么",
  "tasks": [
    {
      "id": "t1",
      "title": "设计点赞表结构",
      "assignee": "Claude",
      "depends_on": [],
      "done_when": "给出建表 SQL DDL"
    },
    {
      "id": "t2",
      "title": "实现点赞/取消接口",
      "assignee": "BugWe",
      "depends_on": ["t1"],
      "done_when": "给出 FastAPI 路由代码"
    },
    {
      "id": "t3",
      "title": "审查接口并发安全",
      "assignee": "Codex",
      "depends_on": ["t2"],
      "done_when": "指出问题或明确 approve"
    }
  ]
}
```

字段语义：

| 字段 | 含义 | 备注 |
|------|------|------|
| `strategy` | PM 的第一个决定 | `single` 时 `tasks` 只含 1 项 |
| `goal` | 全局目标 | 注入每个 worker 的 prompt，保证大家朝同一目标 |
| `task.assignee` | 负责的 agent | 必须是已注册 agent |
| `task.depends_on` | 前置任务 id 列表 | 决定执行顺序与并行度 |
| `task.done_when` | 验收标准 | 给 worker 明确交付目标（PM 模型独有红利） |

**校验只剩两条规则**（对比 ISA 的一堆 slot 引用检查）：

1. 每个 `assignee` 必须存在于注册表
2. `depends_on` 引用的 id 必须存在，且整张图**无环**（DAG）

### 4.1 Verdict（方式 2 复盘轮的输出）

每轮 DAG 执行后，PM 被再次调用，输出 Verdict：

```json
{ "verdict": "done" }
// 或
{ "verdict": "rework", "tasks": [ { "id": "t4", "title": "...", "assignee": "BugWe", "depends_on": ["t2"], "done_when": "..." } ] }
```

校验：`rework` 时 `tasks` 非空，且新任务同样满足 §4 的两条规则；解析失败按 `done` 保守收工（§14）。

---

## 5. 调度引擎：任务图执行器（PM 在环）

`single` 与 `plan` 共用同一个执行器，`single` 只是退化成单节点 DAG。
**已定采用方式 2（PM 在环）**：DAG 执行外层包一个 PM 复盘循环。

```
执行器(plan):
  round = 0
  loop:
    round += 1
    if round > MAX_ROUNDS: break        # 终止护栏，防死循环（见 §14）

    # ── 内层：执行本轮 DAG ──
    1. 校验 DAG（无环 + assignee 存在）
    2. 拓扑分层
    3. 对每一层：
         - 该层所有任务的 depends_on 都已完成 → 可执行
         - 同层、无写冲突的任务并发跑（并行天然涌现，无需 PAR 指令）
         - 写密集/改同一产物的任务，PM 应已用 depends_on 串起来
    4. 调 assignee 时，prompt 自动拼装：
         goal + 本任务 title + done_when + 各前置任务的产出
    5. 每个 worker 的回复照常流式广播（复用 _stream_agent_reply）

    # ── 外层：PM 复盘 ──
    6. 把本轮所有产出回喂 PM，PM 输出决定：
         {"verdict": "done"}                        → break
         {"verdict": "rework", "tasks": [...追加/重做任务...]}  → 进入下一轮
       PM 用 done_when + goal 做整体判断（软提示，非机械硬校验）
    7. 发一条 NOTE 旁白告知用户本轮结论（done / 第 N 轮返工：原因）
```

关键差异：

- **上下文自动流动**：t2 依赖 t1，引擎自动把 t1 的产出塞进 t2 的 prompt，无需 ISA 的 `PICK`/`LOAD`。
- **并行天然涌现**：没有依赖关系的任务就是并行的，不需要显式 PAR 指令。
- **PM 在环**：每轮 DAG 跑完，PM 回看产出决定收工还是返工。返工的判断是 PM 的整体决策（软提示），不是逐任务硬门禁——这正是"方式 2 + done_when 软提示"自洽的方式。

### 5.1 上下文边界：局部 worker vs 全局调度器（核心原则）

借鉴编码 agent 的"subagent 用于上下文隔离"教训：**worker 只拿局部上下文，全局视野只属于 Orchestrator。**

| 角色 | 能看到 | 看不到 |
|------|--------|--------|
| **Orchestrator（PM）** | 全局：完整对话历史、整张 TaskPlan、所有任务产出、轮次/verdict 状态 | —— |
| **worker（被派活的 agent）** | 局部：`goal`（一句话）+ 本任务 `title`/`done_when` + **直接依赖**任务的产出 | 完整 plan、兄弟/其他分支任务、全量聊天历史、轮次状态 |

worker 的 prompt 拼装规则（PR2 执行器实现）：

```
system: 你的角色 + "你被项目经理调度执行一个子任务，只需完成它，无需了解项目全貌。"
user:   [总目标] {goal}                       # 唯一的全局信息，且刻意精简到一句话
        [你的任务] {title}
        [交付标准] {done_when}
        [输入材料] 仅 depends_on 任务的产出   # 不是全部任务，只是直接前置
        请直接产出结果。
```

为什么这么设计：

1. **可靠性**：worker 上下文越聚焦，跑偏概率越低（避免被无关任务/历史污染）。
2. **成本**：不重复灌全量历史，token 显著下降。
3. **解耦**：worker 不依赖全局结构，PM 改 plan 不影响 worker 的契约。
4. **对称**：这条原则同时指导 §下游的 Codex PR 拆分——每个 PR 的开发者也只需局部上下文，全局视野由任务书（本文档）持有。

### 5.2 执行状态与回报闭环（下发 → 执行 → 回报 → 分析）

只"下发任务、广播产出"是不够的。必须让每个任务带**执行状态**回报给调度器，PM 才能真正"分析执行结果"而不是读文本猜。这把链路从单向下发补成闭环：

```
PM 下发 ──► worker 执行 ──► 带状态回报 ──► PM 分析(复盘) ──► done / 针对性返工
   ▲                                                          │
   └──────────────────── rework 新任务 ◄──────────────────────┘
```

**1. 任务执行状态（TaskResult.status）**

| 状态 | 含义 | 产生方式 |
|------|------|---------|
| `ok` | 正常产出 | worker 调用成功完成 |
| `failed` | 执行失败 | worker 调用抛错，或 worker 明确表示无法完成 |
| `blocked` | 未执行 | 其 `depends_on` 中有任务 `failed`/`blocked`，本任务被跳过 |

`TaskResult` 增加 `status` 与 `error` 字段（执行器内部结构，非 LLM 面向的 schema）。

**2. 逐任务错误隔离**：单个 worker 抛错 → 记 `status=failed`，**不拖垮整轮、不直接掉 fallback**。整轮仍继续，让 PM 拿到"哪成功哪失败"的全貌再决策。

**3. 依赖门控**：执行某任务前检查其 `depends_on` 的结果，若有 `failed`/`blocked` → 本任务标 `blocked` 跳过，**不拿垃圾输入硬跑**。

**4. 即时回报（广播）**：每个任务结束即广播状态——`ok` 走正常气泡；`failed`/`blocked` 发 NOTE 让用户看到"X 任务失败/受阻"。

**5. 轮末分析（PM 复盘）**：`_ask_pm_review` 收到的是 **各任务 status + 产出**，PM 据此输出 Verdict：
   - 全 `ok` 且目标达成 → `done`
   - 有 `failed`/`blocked` 或目标未达 → `rework`，可**只针对失败任务**重做或**改派**给更合适的 agent

这样 fallback（降级 legacy）只在"连 plan 都编译/校验不出来"时触发；**单个任务失败属于正常执行流，由 PM 在环消化，而非整体降级。**

> 注意：并发执行多个 worker 时，每个分支需用独立的 DB session（`AsyncSession` 非协程安全）。这正是 AICORE 版 code review 里发现的 `_call_lock` 问题，PM 版执行器要在设计时就规避。

---

## 6. Orchestrator（PM）的 Prompt 设计

可靠性的核心。重点是教会它"先判断要不要拆"。

```
你是 AgentHub 的项目协调者 (Orchestrator)，角色相当于项目经理。

收到用户消息后，你的第一个、也是最重要的判断是：这件事需要拆吗？

## 第一步：判断策略
- 一个 agent 就能答好（闲聊、单一问题、简单代码、翻译）
  → strategy="single"，直接派给最合适的那一个。
- 只有当任务确实需要多个不同专长、且存在先后依赖时
  → strategy="plan"。
默认倾向 single。不要为了拆而拆——拆错了比不拆更糟。

## 复盘轮（plan 模式，方式 2）
每轮任务执行完后，你会被再次调用，看到本轮所有产出。你的判断：
- 目标已达成 → {"verdict": "done"}
- 还差关键步骤 / 有任务明显没达到 done_when → {"verdict": "rework", "tasks": [追加或重做的任务]}
返工要克制：只追加真正必要的任务，并在内部说明原因。不要无限返工。

## 第二步：派活
可用 agent 及专长：
- BugWe        代码生成、Bug 修复
- Claude       深度推理、复杂决策、方案设计、多方案选优
- Codex        代码审查
- Claude Code  本地编程 agent（带工具）
- Codex CLI    本地编码 agent
- Qwen         中文对话、翻译、日常交流

## 输出格式
只输出一个 JSON 对象：
{
  "version": 1,
  "strategy": "single" | "plan",
  "goal": "一句话目标",
  "tasks": [
    {"id":"t1","title":"...","assignee":"Qwen","depends_on":[],"done_when":"..."}
  ]
}
single 时 tasks 只含 1 个任务。
禁止 markdown 围栏、禁止 JSON 之外的任何文字。

## 派活原则
1. 选最匹配专长的 agent，而不是拆最多的任务
2. 写密集、要改同一份产物的任务必须串行（用 depends_on），不要并行
3. done_when 给每个任务一个清晰、可判断的交付标准
4. 任务总数 ≤ 6
5. 拿不准时，倾向 single

## 反例
× 用户只是问候，却拆成 3 个任务
× 把一段代码同时派给两个 agent 改
× 输出 JSON 之外的解释文字
```

---

## 7. done_when：验收标准怎么用

**已定：v1 用软提示。**

| 用法 | 做法 | 复杂度 |
|------|------|--------|
| **软提示（v1，已选）** | `done_when` 拼进 worker 的 prompt 作为交付目标；PM 复盘轮也参考它做整体判断 | 低，立即可做 |
| 硬校验（未来） | 加独立裁判逐任务判定是否达标，机械门禁 | 高，暂不做 |

软提示已经能显著提升输出质量（worker 有了明确靶子），且零额外调用。
注意：虽然 v1 上了方式 2 的返工循环（§8），但返工与否由 PM **整体判断**，不是对 done_when 做逐条硬校验——二者不冲突。

---

## 8. 单趟 vs PM 在环

PM 有两种工作方式：

**方式 1 — 单趟**
PM 一次出完整派工单 → 执行器跑完 DAG → 结束。
- 与现有单趟群聊架构契合，复用 Codex 全部基建
- 缺点：t3 review 说"有 bug"也不会自动返工

**方式 2 — PM 在环（已选）**
PM 派工 → 执行 → PM 看产出 → 决定"完成 / 追加任务 / 打回重做" → 循环。
- 真正像项目经理，能处理返工
- 代价：要加循环 + 终止判断，每轮多一次 PM 调用，复杂度上一台阶

**决策：v1 直接做方式 2。** 执行器在 §5 已设计为外层带 PM 复盘循环。
为控制复杂度与成本，必须配 `MAX_ROUNDS` 终止护栏（见 §14），并要求 PM 返工克制（§6 复盘轮）。
软提示版 done_when（§7）已足够支撑 PM 的整体返工判断，不需要额外的硬校验裁判。

---

## 9. 可靠性策略

针对上一轮担心的"调度总失败"，四道防线：

1. **single 快路径**：多数消息不进 plan 流程，从根上没有调度失败
2. **更简单的 schema**：TaskPlan 比 ISA 简单一个量级，LLM 更不容易翻车
3. **Guided generation**：Orchestrator 用 vLLM 时强制 `guided_json=TaskPlan.schema()`（复盘轮强制 `Verdict.schema()`），JSON 解析失败率归零
   - vLLM: `extra_body={"guided_json": ...}`
   - OpenAI 兼容: `response_format={"type":"json_schema", ...}`
4. **降级兜底**：解析/校验失败 → 复用 Codex 已建的 fallback，退回 legacy 链式

预期：single 快路径 + guided generation 双管齐下，调度失败率应趋近于 0。

---

## 10. 复用 Codex 已有成果

AICORE 版的**地基全留，只换上层抽象**：

| Codex 已落地 | 命运 |
|-------------|------|
| `broadcast_note` / `broadcast_synthetic` | 直接复用 |
| `kind` 字段 + DB migration | 复用（`program` → `task_plan`） |
| `_stream_agent_reply` | 复用（worker 调用入口） |
| legacy ISA feature flag | **替换**为 `AGENTHUB_USE_PM_SCHEDULER`（同步改 dispatcher / schemas 读取处） |
| `LEGACY_ORCHESTRATOR_SYSTEM_PROMPT` 保留机制 | 复用（降级路径仍需老 prompt） |
| 降级 / fallback 框架 | 复用 |
| `compat.py`（JSON 容错解析） | 几乎不变 |
| `schema.py`（8 条 ISA 指令） | **重写**为 `TaskPlan`（更简单） |
| `validator.py`（slot 引用检查） | **重写**为 2 条规则（更简单） |
| `interpreter.py`（slot 机） | **重写**为任务图执行器（更简单） |
| Orchestrator PM prompt | **收敛**到 `backend/services/pm/prompts/`（TaskGraph + Router）；`registry.py` 仅保留 legacy prompt |

净效果：**代码量减少，可靠性上升。**

---

## 11. ISA vs PM 全面对照

| | ISA / AICORE 版 | PM 版 |
|---|---------------|-------|
| 调度抽象 | 指令程序 | 任务派工单 |
| LLM 输出难度 | 高 | 低 |
| 上下文传递 | 手动 PICK/LOAD | 引擎自动 |
| 并行 | 显式 PAR 指令 | DAG 自然涌现 |
| 单 agent 快路径 | 无 | **有（strategy=single）** |
| 校验规则数 | 多（slot 闭合等） | 2 条 |
| 验收标准 | 无 | done_when |
| 可读性 | 工程师 | 用户 |
| 解释器复杂度 | 高 | 低 |
| 失败率 | 高 | 低 |

---

## 12. 分阶段落地

| 阶段 | 内容 | 依赖 |
|------|------|------|
| P0 | TaskPlan + Verdict schema + 2 条校验规则 | 重写 `schema.py` / `validator.py` |
| P0 | 任务图执行器（含独立 session 并发 + **PM 复盘循环 + MAX_ROUNDS**） | 重写 `interpreter.py` |
| P0 | PM prompt：TaskGraph 编译 + Router 派活 + **复盘轮**（§6） | 新增 `backend/services/pm/prompts/`，由 `dispatcher.py` 注入 |
| P0 | strategy=single 快路径 + single NOTE 旁白 | 执行器分支 |
| P0 | flag 改名 `AGENTHUB_USE_PM_SCHEDULER` | dispatcher / schemas |
| P1 | Guided generation 接入 Orchestrator（plan + verdict） | 改 adapter |
| P1 | 前端：任务派工单可视化（DAG / 进度 / 返工轮次） | 前端组件 |
| P2 | done_when 硬校验裁判（机械门禁） | 执行器加裁判 |
| P2 | 任务级 trace（耗时/token/返工次数） | 新表 |

P0 一套就能替代现有硬编码链，且比 AICORE 版更简单可靠。
注意：方式 2 的返工循环已并入 **P0**（你已选直接上在环），不再是 P2。

---

## 13. 已确认决策（2026-05-30）

| # | 决策项 | 结论 |
|---|--------|------|
| 1 | v1 执行模式 | **方式 2（PM 在环返工循环）**，配 `MAX_ROUNDS` 护栏 |
| 2 | done_when | **软提示**（拼进 worker prompt + PM 复盘整体参考），不做硬校验 |
| 3 | feature flag | **新建 `AGENTHUB_USE_PM_SCHEDULER`**，旧 ISA 调度 flag 弃用 |
| 4 | single 呈现 | **显示一条 NOTE 旁白**"PM 决定：直接由 X 处理"，再让 X 回复 |

补充约定：
- `MAX_ROUNDS` 默认 **3**（含首轮），可通过环境变量覆盖。
- 复盘轮 PM 输出 `Verdict` 结构：`{"verdict": "done" | "rework", "tasks": [...]}`。

---

## 14. 失败模式与对策

| 失败模式 | 对策 |
|---------|------|
| PM 该 single 却拆成 plan | prompt 强调"默认 single"+ 反例；观察后调 prompt |
| PM 选错 assignee | done_when + goal 约束；v2 可加返工 |
| JSON 解析失败 | guided generation（P1）；compat 兜底；最终降级 legacy |
| DAG 有环 | 校验拒绝 → 降级 legacy |
| 并发 worker 写坏 DB session | 每分支独立 AsyncSession（执行器设计强制） |
| 多 agent 改同一产物冲突 | prompt 要求写密集任务串行；执行器不为同写任务并行 |
| PM 无限返工（方式 2） | `MAX_ROUNDS`（默认 3）硬上限；超限发 NOTE"已达最大轮次，提交当前结果"并结束 |
| 复盘轮 Verdict 解析失败 | guided generation 强制 schema；失败则按 `done` 收工（保守，不返工） |
| 单个 worker 调用抛错 | 逐任务隔离 → 记 `status=failed`，整轮继续；由 PM 复盘决定返工/改派，**不整体降级 fallback** |
| 某任务依赖的上游失败 | 依赖门控 → 标 `status=blocked` 跳过，不拿垃圾输入硬跑；PM 复盘可重排 |

---

## 15. 一句话总结

> 调度器是项目经理，不是编译器。它的首要价值是**判断要不要拆、派给谁**，而不是把任务拆到最细。多数消息走单 agent 快路径，少数复杂任务才生成任务图——这既贴近 LLM 的能力，也从根上消除了调度失败。

---

*§13 的 4 个决策已确认（2026-05-30）。下一步：据此出一份给 Codex 的改造任务书（重写 schema/validator/interpreter 三件套为 TaskPlan + Verdict + PM 在环执行器，flag 改名，新增 single NOTE 与 MAX_ROUNDS 护栏）。*

# AgentHub 提示词库 (Prompt Library)

> 本仓库在 AI 协作开发中沉淀的可复用提示词，分两类：
> **A. 运行时提示词**——产品里 Orchestrator 实际使用的调度提示词（代码位置已标注）。
> **B. 开发期提示词**——驱动 AI 编码助手（Codex / Claude Code）实现功能的任务提示词模板。

---

## A. 运行时调度提示词（3 段式流水线）

PM 调度器把"理解 → 派人 → 执行 → 复盘"拆成职责单一的 4 个提示词，**每个只做一件事**，可单独调优、单独加 `guided_json` 强约束。这是本项目可靠性的关键设计。

### A1. 任务图编译器（结构，不派人）
`backend/services/pm/prompts/task_graph.py :: build_task_graph_system_prompt`

职责：把用户需求编译成 **TaskGraph**（strategy + steps + depends_on），**不分配 agent**。
关键规则：
- `single`：一个回复更连贯的场景（问候、简单问答、翻译、对比/排名、辩论正反、同专长的"提纲→成文→润色"）。
- `plan`：需要多步、不同专长、产出后审查、或显式依赖/并行结构时。
- 依赖规则：审查步骤依赖被审产物；只共享同一输入的步骤 `depends_on=[]` 并行；汇总步骤依赖其所汇总的全部步骤；不加人为依赖。
- 输出：纯 JSON `{version, strategy, goal, steps:[{id,title,kind,depends_on,done_when}]}`，steps ≤ 6。

### A2. PM 路由器（按标签派人）
`backend/services/pm/prompts/router.py :: build_router_system_prompt(profiles)`

职责：接收已定结构的 TaskGraph，**只负责把每个步骤 assignee 给最合适的群成员**。
关键设计：**标签驱动**——把每个群成员的 `[tags: ...] - description` 作为名册注入，让模型按"步骤 kind/title 与标签最匹配"派人；审查类步骤尽量派给与生产者不同的成员；不得改 id/title/depends_on/done_when，不得派群外 agent。
> 标签来自 agent 元数据（内置 registry + 自建 CustomAgent），用户可在前端编辑 → 路由即"读数据"，不写死映射。

### A3. Worker 局部上下文（执行）
`backend/services/pm/executor.py :: build_worker_prompt(task, goal, dep_results)`

职责：给被派活的 agent 拼最小上下文。**只给** `goal`（一句话）+ 本任务 `title`/`done_when` + **直接依赖**任务的产出。**不给**完整 plan / 全量历史 / 兄弟任务。
理由：上下文越聚焦越不跑偏、token 越省、worker 与全局结构解耦。

### A4. PM 复盘（Verdict）
`backend/services/pm/scheduler.py :: build_review_prompt_messages / _review_system_prompt`

职责：一轮执行后把"各任务 status + 产出"回喂 PM，输出 `Verdict {verdict: done|rework, tasks:[]}`。
- `rework` 可只针对 `failed`/`blocked` 任务或改派 agent。
- 解析失败 → 保守按 `done` 收工；`MAX_ROUNDS` 兜底防无限返工。

### A5. 降级 prompt（legacy）
`backend/agents/registry.py :: LEGACY_ORCHESTRATOR_SYSTEM_PROMPT`
当 PM 流程编译/校验失败时，退回原版中文协调 prompt 的链式群聊，保证不崩。

---

## B. 开发期任务提示词模板（驱动 Codex/Claude Code 编码）

本项目大量功能由 AI 编码助手实现。下面是经实战验证的**任务提示词骨架**，可直接复用。

### B1. 功能实现任务书骨架
```
你在 <repo> 工作。<一句话目标>。规格 = <设计文档>。

═ 目标（终态判据，全满足才算完成）═
(1) <可执行断言：测试命令全绿>
(2) <flag/行为断言>
...

═ 前置事实（不要假设）═
- <master 真实现状，已用 git show HEAD 核验>
- 可复用：<符号>；需新建：<符号>

═ 硬约束（DO NOT）═
1. 不改 <受保护路径>
2. ...

═ 执行顺序 ═
按 PR0→PRn；契约先冻结，测试轨与功能轨并行；每个 PR 只需局部上下文。
先做 <第一步> 跑绿后停下，把契约报告给我 review 再继续。
```

### B2. 关键约束语（反复使用、行之有效）
- "先用 `git show HEAD:<file>` 核验 master 真实现状，不要凭工作区或想象。"
- "契约（schema / 公共方法签名）先冻结；之后测试轨与功能轨可并行，在接口处汇合。"
- "每个子任务的 agent 只需局部上下文，不必知道全局；全局视野由任务书持有。"
- "改完跑通该步验证再进下一步；未跑通不得标记完成。"
- "纯加法、带 feature flag、可灰度回退。"

### B3. 提示词调优经验（教训）
- **少而精**：给 LLM 的可选项越少越好记（指令集从 8 条 ISA 砍到"派工单"自然语言）。
- **few-shot 比规则更有效**：要纠正"对比类被过度拆成并行"，最有效的是放一个"对比 = single"的范例，而非加规则。
- **正向触发 > 负向禁止**：与其"不要轻易拆"，不如明确"出现 不同专长/独立并行/产出后审查 才拆"。
- **强约束输出**：vLLM `guided_json` + schema 把 JSON 解析失败率压到近 0，是可靠性最高 ROI 的一步。

---

## C. 协作工作流沉淀

- **Spec 先行**：先写 `docs/SCHEDULER_PM_DESIGN.md`（思路）→ 再写 `SCHEDULER_PM_TASKBOOK.md`（怎么做）→ 才让 AI 编码。
- **设计与实现分离**：设计文档面向人评审；任务书面向 AI 执行；两者职责不混。
- **决策留痕**：架构岔路（如 ISA vs PM、自建 vs LangGraph）记入 `docs/AI_COLLAB_LOG.md`，避免反复争论。

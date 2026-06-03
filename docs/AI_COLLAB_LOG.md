# AI 协作开发记录 (AI Collaboration Log)

> 记录 AgentHub 开发过程中如何与 AI（Claude Code / Codex）协作：关键决策、架构转折、踩坑与修复。
> 配套：`CLAUDE.md`（规则）、`docs/PROMPT_LIBRARY.md`（提示词库）、`docs/SCHEDULER_PM_DESIGN.md`（设计）。

---

## 1. 协作模式

采用 **"AI 设计调研 → 人决策 → AI 编码 → AI 验证 → 人审"** 的循环：

1. **调研**：用只读探索 agent 扫描代码库，定位调度器现状（入口、路由、状态管理、硬编码点）。
2. **设计**：AI 产出设计文档（思路 + 取舍对照表），人在岔路处拍板。
3. **任务书**：把设计翻译成面向编码 agent 的任务书（PR 拆分、DO/DON'T、自验证命令）。
4. **编码**：Codex/Claude Code 按任务书逐 PR 实现，契约先冻结后并行测试/功能。
5. **验证**：跑 pytest + 前端 build + 浏览器预览读控制台，AI 自查再交人审。

---

## 2. 关键架构决策与转折

### 决策 1：调度抽象从 ISA 转向 PM（推翻重来）
- **初版**：设计过 AICORE/ISA 风格调度器（`LOAD/PICK/CALL/EMIT` 指令 + slot 寻址，代号 AHIR）。
- **问题**：逼 LLM 输出低级指令编码，违背训练分布，JSON 输出不稳、频繁降级；抽象太低，人和模型都难读。
- **转向**：改为**项目经理（PM）模型**——Orchestrator 输出自然语言"派工单"（TaskPlan），把抽象拉到 LLM 舒适区。
- **结果**：AHIR 代码整体废弃，PM 调度器重建于 `backend/services/pm/`。可靠性与可读性双升。

### 决策 2：PM 的首要技能是"判断要不要拆"，不是"拆得多"
- 借鉴编码 agent 的硬教训（Cognition《Don't Build Multi-Agents》）：对需连贯上下文的任务，单个强 agent 常胜过一队互相派活的 agent。
- 落地：`single` 快路径承接多数消息（问候/简单问答/对比/翻译），从根上消除"调度失败"；只有真需多专长才 `plan`。

### 决策 3：拆成 3 段式提示词流水线（职责单一）
- 实测发现"一个大 prompt 既判结构又派人"不稳。拆为：**TaskGraph 编译（结构）→ Router（按标签派人）→ Verdict（复盘）**，每段单独调优、单独加 `guided_json`。

### 决策 4：标签驱动路由，而非硬编码映射
- "翻译→Qwen、审查→Codex"不写死在 prompt 里，而是**读取 agent 的能力标签**注入路由器名册；用户可在前端编辑标签 → 映射即数据。

### 决策 5：执行状态闭环（下发→执行→回报→分析）
- 早期只"下发+广播产出"，缺回报。补上 `TaskResult.status(ok/failed/blocked)`：单 worker 失败只记 `failed` 不拖垮整轮，依赖失败标 `blocked`；PM 复盘据 status 决定返工/改派。fallback 只留给"plan 起不来"。

### 决策 6：上下文边界（局部 worker / 全局 PM）
- 借鉴 subagent 上下文隔离：worker 只拿 `goal + 本任务 + 直接依赖产出`；全局视野只属于 Orchestrator。降跑偏、省 token、解耦。

### 决策 7：不引入 LangGraph
- 评估后判定：当前规模 + 已有 FastAPI/WS/SQLite 基建 + CLI 类 agent 不吃 LangChain 抽象 → 自建 ~150 行执行器 ROI 更高。LangGraph 留作"需要持久化/可恢复运行"时的备选。

### 决策 8：前端容器选 B（聊天流 + 侧边任务面板）
- 对比"全进聊天流"vs"聊天 + 侧栏"，选后者（对齐 Devin/Codex/Cursor）：对话归聊天流，结构化 DAG/状态归 `SchedulerSidebar`，复杂任务不压垮聊天。chat↔panel 双向跳转。

---

## 3. 踩坑与修复（Debug 记录）

| 现象 | 根因 | 修复 |
|------|------|------|
| 大部分任务只走 single | Orchestrator prompt 三重偏向 single、无 plan 正向触发、无示例 | 重写：明确 plan 触发条件 + 并行规则 + few-shot；后拆为 task_graph/router |
| 调优 prompt 不生效 | 改了历史遗留的 `registry.PM_ORCHESTRATOR_SYSTEM_PROMPT`，而真正生效的是 dispatcher/prompts | 收敛到 `services/pm/prompts/` 单一来源 |
| 选型张冠李戴（翻译派给 Codex） | 路由只喂 agent 名、没喂标签 | Router 注入 `[tags] - description` 名册 |
| 并行任务输出仍"串行" | `_commit_and_broadcast_message` 每 chunk `commit` SQLite，并发流抢写锁 | 待办：流式只推 WS、完成才落库 + 节流 checkpoint |
| 侧面板展开卡顿 | `ArtifactDrawer` 是 flex 成员，展开改聊天列宽 → 长消息 reflow | 改 `fixed + transform` 滑入，不参与主栏布局；进度浮卡 transform 让位 |
| **整页白屏** | `ChatPanel` 把 `useMemo` 放在 `if(!session) return` 之后 → 两次渲染 Hooks 数量不一致 | 把所有 Hooks 移到 early return 之前、空值安全 |

> 调试方法：启动 vite 预览读浏览器控制台，直接拿到 React 报错（"change in the order of Hooks"），精准定位而非猜。

---

## 4. 沉淀的协作规范（产物）

- **Spec**：`docs/project_require.md`（需求）、`docs/SCHEDULER_PM_DESIGN.md`（设计）
- **任务书**：`docs/SCHEDULER_PM_TASKBOOK.md`（PR 拆分、DO/DON'T、自验证）
- **Rules**：`CLAUDE.md` + `.cursorrules`
- **Prompt 库**：`docs/PROMPT_LIBRARY.md`（运行时 3 段式 + 开发期任务模板）
- **UI 原型**：`docs/mockups/`（折叠/并行/双栏布局静态原型）

---

## 5. 经验总结

1. **设计先行、文档分层**：思路文档给人看，任务书给 AI 执行，职责不混。
2. **契约先冻结**：schema/接口定好，测试与功能并行，AI 多线推进不打架。
3. **核验真实现状**：让 AI 用 `git show HEAD` 核验，别让它基于工作区或想象改错地方。
4. **少而精 + few-shot**：纠正 LLM 行为，范例比规则更有效。
5. **强约束输出**：`guided_json` + schema 是可靠性最高 ROI 的一招。
6. **不过度设计**：ISA、LangGraph 都曾差点过度工程；以"当前需求是否被证明"为准绳。

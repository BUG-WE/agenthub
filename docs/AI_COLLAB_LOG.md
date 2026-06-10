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

## 1.5 多 AI 协作分工（Claude + Codex 双线）

本项目由 **Claude（Claude Code）** 与 **Codex（Codex Desktop + in-app browser）** 两个 AI 协作完成，分工互补、记录可追溯。按工作目录统计，`~/.codex/sessions/` 下与本项目（`D:\MyProject\agenthub`）相关的 Codex 会话 **约 50 个**（2026-05-22 → 06-09），可分三类：

| 类别 | 数量 | 说明 |
|------|------|------|
| **① 人机开发会话** | ~10+ | 真正的设计/编码协作（见下方时间线） |
| **② 运行时 Codex-as-worker** | 多数 | AgentHub 通过 `codex_cli` provider 把 Codex CLI 当群成员调用——是产品运行证据，非开发对话 |
| **③ 连接/冒烟测试 + 安全审批子调用** | 若干 | "回答 1+1""Explain why 7 is prime" 等适配器连通性测试 |

**① 人机开发会话时间线（与 Claude 线高度镜像，印证"Claude 设计 → Codex 执行")**

| 日期 | 会话 |
|------|------|
| 05-22 | 初始化 git 仓库 + conda 环境 |
| 05-26 | 「规划 Orchestrator 调度、是否为 agent、处理器流水线/计组思路」——与本对话开场同题 |
| 05-29 | `/goal 完成 SCHEDULER T1–T11`（AHIR 任务书执行）+ 完善群聊（对齐飞书） |
| 05-30 | `/goal 全新构建 PM 式群聊调度器` + 网页生成 diff 加载体验 |
| 06-02 | 「详情页点击卡，没 codex 边栏丝滑」（侧面板 reflow 卡顿） |
| 06-03 | 学习 how-claude-code-works 工具系统 → 规划工具架构 |
| 06-07 | 设置面板规划 |

| AI | 承担 | 代表性产出 |
|----|------|-----------|
| **Codex** | 立项调研、工具/Plugins 系统、CLI 适配、调度器执行(`/goal`)、大量 UI 编码与调试 | `services/tools/`、`ToolCall` 表、`/tools`、`ToolManagerPanel`、群聊/产物/Diff 前端 |
| **Claude** | 调度器设计、PM 三段式提示词、前端 B 布局/bug、交付文档 | 本日志 + `SCHEDULER_PM_DESIGN/TASKBOOK` + `PRD` + `TECH_ARCHITECTURE` |

**Codex 线的关键贡献（对应需求 §2.3 工具集/Plugins）**
1. **立项调研**：先与 Codex 厘清"AgentHub 是 hub 还是 agent"、对比 Coze、技术栈选型、抄录核心功能需求 → 形成最早的 Spec。
2. **工具架构 V1**：读开源参考（how-claude-code-works 的 tool-system）后定方案——**"开源工具优先，不引 LangChain/CrewAI 整套 runtime"**，自研统一工具控制平面（契约 / 权限 / 事件流 / 持久化 / Artifact 落库）。落地为 `backend/services/tools/` + `ToolCall` 表 + `/tools` 路由 + `ToolManagerPanel`。
3. **长/短上下文适配**：`artifact.read` 增加 `max_chars / range / summary_only`——大产物只回摘要 + 引用，兼顾长上下文与短上下文模型，避免撑爆上下文。
4. **CLI Agent 适配**：适配 Claude Code / Codex CLI / Gemini CLI，展示中间执行步骤与工具调用；`CustomAgent.command_path / working_dir / tool_names` 即此产物（per-agent 工具子集）。
5. **协作方式创新**：大量迭代经 **in-app browser**（Codex 直接看运行中的 `localhost:3000` 页面 + 控制台）驱动——"看着真实界面改 UI/调 bug"，而非盲改。

**协作工具链**：Claude Code（设计/文档/调度）、Codex Desktop（工具/CLI/UI 编码）、in-app browser（实时预览驱动调试）、只读探索 agent（代码库定位）。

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
| 并行任务输出仍"串行" | 流式每 chunk `commit` SQLite，并发流抢写锁 | ✅ 已修：流式 `_broadcast_message` 只推 WS + `_checkpoint_message` 节流落库（`_STREAM_DB_CHECKPOINT_*`）+ 完成才 commit |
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

# AgentHub 开发计划

> **本计划是 [docs/project_require.md](docs/project_require.md) 的执行细化版本**。Spec 为准，本文档为路线图与进度跟踪。

---

## 项目简介

AgentHub 是一个**以 IM（即时通讯）为核心交互范式**的多 Agent 协作平台。用户通过聊天列表、@提及、群聊等方式与多个 AI Agent 协同，产出代码、网页、Diff 等富媒体产物，内联渲染、可预览可操作。

**当前形态**：Web 端（spec §2.6 主力端）。桌面端 / 移动端 / 部署流水线均为【P2】，本阶段不做。

---

## 范围边界

| 在范围内 | 不在范围内（spec 【P2】） |
|---------|------------------------|
| Web 端完整功能 | 桌面端本地文件系统访问 |
| IM 单聊 / 群聊 / Orchestrator | 移动端 H5 / App |
| 内联产物卡片 + iframe 沙箱预览 | 真实部署流水线（CI/CD、容器化） |
| 抽屉编辑器（Monaco / textarea） | 对话式局部修改（选中代码 → 局部 patch） |
| 一键应用 Diff（self-contained，仅作用于会话内 artifact） | PPT 动效浏览 |
| 自建 Agent + 统一 Adapter | 版本历史回溯 |

---

## 阶段一：标准 IM 聊天流与模型适配  ✅ 已完成

> 目标：跑通"用户发消息 → Agent 流式回复"的完整链路。

| 序号 | 模块 | 状态 |
|------|------|------|
| 1.1 | 前端聊天界面（会话列表 + 聊天窗口 + 气泡） | ✅ |
| 1.2 | WebSocket 长连接 + 流式消息 | ✅ |
| 1.3 | 后端消息路由（单聊/群聊分发） | ✅ |
| 1.4 | 统一 Adapter 层（OpenAI/vLLM/Anthropic/Claude Code/Codex/Gemini CLI/Qwen） | ✅ |
| 1.5 | SQLite 持久化（ChatSession / ChatMessage / CustomAgent / AppSetting） | ✅ |
| 1.6 | 会话管理（新建 / 切换 / 置顶 / 归档 / 删除 / 历史加载） | ✅ |

---

## 阶段二：Orchestrator 群聊分工与链式发言  🟡 部分完成

> 目标：群聊中由协调器拆解任务，子 Agent 接力回复。

| 序号 | 模块 | 状态 | 备注 |
|------|------|------|------|
| 2.1 | @提及解析 + 选择器 | ✅ | |
| 2.2 | Orchestrator 协调器 | 🟡 仅有 system prompt | **输出未结构化、未驱动调度** |
| 2.3 | 链式调度引擎 | ❌ 硬编码 | `for agent_meta in list_group_agents()` 按 registry 顺序串行，Orchestrator 决策被丢弃 |
| 2.4 | 群聊消息流展示（多角色气泡） | ✅ | |
| 2.5 | Agent 注册表（builtin + custom） | ✅ | |

⚠️ **2.2 / 2.3 是答辩硬伤**：spec §3 评分明确写"是否存在硬编码"。已列入阶段四 P0。

---

## 阶段三：富媒体产物内联卡片与右侧编辑预览  ✅ 已完成

> 目标：产物渲染成可交互卡片，全屏编辑预览。

| 序号 | 模块 | 状态 |
|------|------|------|
| 3.1 | 产物协议（agenthub-artifact JSON fence + 自动识别） | ✅ |
| 3.2 | 产物解析器（services/artifacts.py） | ✅ |
| 3.3 | 代码卡片组件（带语言标签、行号缩略） | ✅ |
| 3.4 | 右侧抽屉面板（textarea 编辑 + 保存回 DB） | ✅ |
| 3.5 | HTML iframe 沙箱预览 + 视口切换 + 错误捕获 | ✅ |
| 3.6 | 产物下载（HTML / file / code） | ✅ |
| 3.7 | 多任务并发（同会话多 prompt、跨会话多 task） | ✅ |
| 3.8 | 上下文连续（artifact 注入 message history） | ✅ |

---

## 阶段四：Spec §2.1 / §3 硬指标补齐  🚧 进行中

> 目标：补齐 spec 明确要求但当前缺失的核心交互，消除答辩硬伤。

按 **答辩 ROI = 评分权重 × spec 显性度 ÷ 工作量** 排序：

### 4.1 WebSocket 连接加固【P0】  ·  评分关联 §3 IM 体验  ·  0.5 天

| 子任务 | 文件 |
|--------|------|
| 指数退避 1s→2s→4s→8s→16s→30s 封顶 | `useWebSocket.js` |
| visibilitychange / online 事件触发即时重连 | `useWebSocket.js` |
| 心跳 ping / pong（30s 间隔，超时主动 close） | `useWebSocket.js` + `routers/chat.py` |
| 重连后对所有缓存 session 增量 `fetchMessages` 对账 | `App.jsx` + `useWebSocket.js` |
| UI 横幅"连接已断开，正在重试…（第 N 次）" + 手动重连按钮 | `ChatPanel.jsx` |
| 发送失败入 pendingSends，重连后自动重发 | `App.jsx` |

### 4.2 真 Orchestrator 调度【P0】  ·  评分关联 §3 "是否存在硬编码"  ·  1.5 天

| 子任务 | 文件 |
|--------|------|
| Orchestrator system prompt 强制 JSON 输出 `{plan:[{agent,task}]}` | `agents/registry.py` |
| `services/orchestrator.py` 新增：解析 plan、按 plan 顺序调度 | 新文件 |
| `dispatcher._run_group_flow` 替换为 plan-driven dispatch（删除 `list_group_agents` 硬编码） | `services/dispatcher.py` |
| 子 Agent 失败降级：返回错误信号 → 再问 Orchestrator "X 失败，谁兜底" → 重新调度 | 同上 |
| 全部完成后 Orchestrator 发 summary 汇总 | 同上 |
| 前端展示"任务流水线"卡片：列出 plan 每步状态（pending/running/done/failed） | `MessageBubble.jsx::TaskStatusCard`（已有结构，需联通） |

### 4.3 一键应用 Diff【P0】  ·  评分关联 §2.1 + §2.2 容错 + §3 创新  ·  1 天

**约束**：不碰本地文件系统。base 仅从同会话历史 artifact 中找。

| 子任务 | 文件 |
|--------|------|
| `services/patches.py`：unified diff 解析 + 应用（±2 行偏移容错） | 新文件 |
| 依赖：`unidiff==0.7.5`（10KB 纯 Python） | `requirements.txt` |
| 后端 endpoint `POST /artifacts/apply-patch` | `routers/sessions.py` |
| base 自动识别：按 `+++ b/foo.html` 在会话历史里找文件名匹配的 artifact | 同上 |
| 失败 hunk 列表 + 行号 + 失败原因 | `services/patches.py` |
| 前端 diff 卡片"应用到 `<filename>`" 按钮（无匹配时灰显） | `ArtifactDrawer.jsx::DiffPreview` |
| 成功：会话插入新 code artifact（v2），原文件保留 | `services/dispatcher.py` |
| 失败：modal 显示冲突 hunk + "保存为 .rej 文件"降级 | `ArtifactDrawer.jsx` |
| 创新加分：失败 hunk 在 diff 视图黄色高亮 + tooltip | `DiffPreview` |

### 4.4 重新生成 Retry【P0】  ·  评分关联 §2.1 消息交互  ·  0.5 天

| 子任务 | 文件 |
|--------|------|
| 后端 endpoint `POST /sessions/{id}/messages/{msg_id}/regenerate` | `routers/sessions.py` |
| 删除指定 assistant msg 及之后，从前一个 user msg 重新触发 dispatcher | `services/dispatcher.py` |
| 前端 hover assistant 气泡显示 "↻ 重新生成" 按钮 | `MessageBubble.jsx` |

### 4.5 复制代码【P0】  ·  评分关联 §2.1 消息交互  ·  0.5 天

| 子任务 | 文件 |
|--------|------|
| code artifact 卡片右上角加 📋 复制按钮（navigator.clipboard） | `MessageBubble.jsx::ArtifactCard` |
| Markdown 渲染中的 ``` 代码块加复制按钮 | `MarkdownMessage.jsx` |
| 抽屉编辑器顶部加复制全部按钮 | `ArtifactDrawer.jsx` |

**阶段四合计：4 天**

---

## 阶段五：体验完善与上下文管理  📋 待开始

> 目标：补齐 spec §2.1 体验完整性。

| 序号 | 任务 | 优先级 | 评分关联 | 工作量 |
|------|------|-------|---------|-------|
| 5.1 | 引用 / 回复指定消息 | P1 | §2.1 消息交互 | 0.5 天 |
| 5.2 | Pin 关键消息/产物作为上下文锚点 | P1 | §2.1 上下文管理 | 1 天 |
| 5.3 | 全文搜索（messages content，非仅 title） | P1 | §2.1 会话管理 | 1 天 |
| 5.4 | 消息打字机效果优化（字符级流而非块级） | P1 | §3 创新加分 | 0.5 天 |

**阶段五合计：3 天**

---

## 阶段六：交付物准备  📋 答辩前

> 对应 spec §4 团队交付物清单。

| 序号 | 交付物 | spec 引用 |
|------|--------|----------|
| 6.1 | PRD（用户旅程图、交互原型、消息状态机、Agent 元数据定义） | §4.1 |
| 6.2 | 技术架构文档（系统架构图、Multi-Agent 时序图、Adapter 接口、DB 设计） | §4.2 |
| 6.3 | 可运行 Demo（README 一键启动指南） | §4.3 |
| 6.4 | AI 协作开发记录（Prompt 库、Skill 沉淀、`.claude/` 规则） | §4.4 |
| 6.5 | 3 分钟 Demo 视频（单聊 → 群聊@多 Agent → 产物预览/部署） | §4.5 |

⚠️ **§4.4 AI 协作开发记录** 关联 §3 第一权重 **AI 协作能力 30%**，需贯穿全过程沉淀，不要最后补。建议在 `docs/ai-collab/` 实时记录。

---

## 评分维度对齐表（spec §3）

| 维度 | 权重 | 已覆盖 | 待补 |
|------|-----|-------|------|
| AI 协作能力 | **30%** | `.claude/` 配置存在 | §6.4 Prompt 库 / Skill 沉淀（贯穿全程） |
| 功能完整度 | **25%** | IM 核心 ✅ | 阶段四 4.2 真 Orchestrator（删除硬编码）|
| 生成效果质量 | **20%** | iframe 沙箱 ✅、多视口 ✅、错误捕获 ✅ | 阶段五 5.4 打字机优化 |
| 代码理解度 | **15%** | Adapter 层 ✅、WS 多 session 订阅 ✅ | 阶段六 6.2 架构文档说清楚 |
| 创新与产品感 | **10%** | iframe 错误捕获、多 session 并发 | 阶段四 4.3 Diff 冲突高亮、阶段五 5.4 流式优化 |

---

## 执行时间线（建议）

```
Week 1
  Day 1     4.1 WebSocket 加固 (0.5d) + 4.5 复制代码 (0.5d)
  Day 2-3   4.2 真 Orchestrator (1.5d)
  Day 4     4.3 Diff Apply 后端 + 前端入口 (1d)
  Day 5     4.3 Diff 冲突 UI 收尾 + 4.4 Retry (0.5d + 0.5d)

Week 2
  Day 1     5.1 引用 (0.5d) + 5.4 流式优化 (0.5d)
  Day 2     5.2 Pin
  Day 3     5.3 全文搜索
  Day 4-5   6.1-6.5 交付物（PRD、架构文档、Demo 视频、AI 协作记录）
```

---

## 技术栈

| 层 | 技术 | 用途 |
|----|------|------|
| 前端框架 | React 18 + Vite | 快速开发，热更新 |
| 样式 | Tailwind CSS | 原子化样式 |
| 图标 | Lucide React | 轻量图标 |
| 代码编辑 | Monaco Editor / textarea | 抽屉编辑器 |
| Markdown | react-markdown + remark-gfm | 消息渲染 |
| 后端框架 | FastAPI（async） | 高性能 API |
| 实时通信 | WebSocket（多 session 订阅） | 流式 + 并发 |
| ORM | SQLAlchemy 2.x async | 数据访问 |
| 数据库 | SQLite（aiosqlite） | 零配置持久化 |
| LLM | OpenAI SDK / Anthropic SDK / httpx | 适配器底层 |
| Diff（待加） | unidiff | 阶段四 4.3 |

---

## 文档索引

- [docs/project_require.md](docs/project_require.md) — **官方需求规范（Source of Truth）**
- [README.md](README.md) — 启动指南
- 本文档 — 执行路线图与进度

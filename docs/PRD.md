# AgentHub 产品设计文档 (PRD)

> 交付物 §4.1。含用户旅程、核心交互原型、消息状态机、Agent 元数据定义。
> 配套：`docs/TECH_ARCHITECTURE.md`（技术架构）、`docs/mockups/`（UI 静态原型）。

---

## 1. 产品定位

**AgentHub** —— 以 **IM（即时通讯）聊天为核心交互范式**的多 Agent 协作平台。把每个 AI Agent 具象成聊天"联系人"，用户像用飞书/Slack 一样，通过单聊、群聊 @、对话创建代码/网页/Diff 等产物。群聊里由**项目经理式协调器（Orchestrator）**拆解需求、派给专长 Agent、并行执行、汇总收口。

**四条设计理念**
1. **IM 统一化**：Agent = 联系人，降低认知成本。
2. **多语境并行**：多会话、多任务独立推进。
3. **群聊式协同**：中枢协调器让多 Agent 互补输出。
4. **产物即时化**：代码/网页/Diff 内联气泡，可预览、可编辑、可应用。

---

## 2. 目标用户与画像

| 画像 | 诉求 | 高频场景 |
|------|------|---------|
| 开发者 | 让多个 AI 分工写/审/改代码 | 群聊：设计→实现→审查 流水线 |
| 产品/运营 | 快速产出网页、文案、方案 | 单聊生成 + 内联预览 + 局部改 |
| 重度 AI 用户 | 统一管理多家模型/CLI Agent | 自建 Agent、配置标签与工具 |

---

## 3. 用户旅程（User Journey）

```mermaid
flowchart LR
    A[打开 AgentHub] --> B{选择交互}
    B -->|单聊| C[选一个 Agent 联系人]
    B -->|群聊| D[建群 + 拉入多个 Agent]
    B -->|自建| E[配置 Agent: prompt/标签/工具]

    C --> F[发消息/附件]
    F --> G[Agent 流式回复 + 内联产物卡]
    G --> H[预览/编辑/复制/应用Diff/重生成]

    D --> I[发复合需求 或 @指定成员]
    I --> J[Orchestrator 拆解→派人]
    J --> K[侧栏实时 DAG: 并行执行/状态]
    K --> L[各成员产出气泡 + PM 汇总]
    L --> H

    H --> M[Pin 关键产物为上下文锚点]
    M --> N[继续追问/迭代]
    N --> F
```

**核心高光链路**（对应 §4.5 演示）：单聊创建组件 → 群聊 @ 多 Agent 协同修改 → 产物实时预览。

---

## 4. 核心交互原型

> 静态原型见 `docs/mockups/`（折叠/并行/双栏布局）。

### 4.1 单聊（1v1）
- 左侧联系人/会话列表（新建、置顶、归档、搜索、按活跃倒序）。
- 右侧聊天窗：文本/代码/图片/附件，流式打字，产物内联卡片。
- 消息操作（hover）：引用、Pin、重新生成、复制、展开全屏。

### 4.2 群聊（Multi-Agent 协同）
- 一个会话含多个 Agent 成员；`@成员` 定向，或交 Orchestrator 自动分派。
- **右侧任务面板（SchedulerSidebar）**：进度列表 + SVG DAG + 每任务 ok/进行/失败/受阻状态，点节点跳转到对应消息。
- PM 以群成员身份发"派工单 / 复盘 / 汇总"消息。

### 4.3 产物预览与编辑
- 内联卡片：HTML 用 iframe 沙箱、Markdown 实时渲染、Diff 视图。
- `ArtifactDrawer` 抽屉：预览/编辑切换，保存回写 DB，下载；Diff 一键应用到会话内同名产物（冲突 hunk 高亮 + .rej 降级）。

### 4.4 自建 Agent 与工具
- 表单配置：System Prompt、能力标签（驱动 PM 路由）、provider/凭据、可用工具子集（`tool_names`）。
- `ToolManagerPanel`：查看内置工具、依赖检测、调用用量统计。

---

## 5. 消息状态机

### 5.1 消息生命周期
Draw.io 源文件：[message_lifecycle.drawio](./message_lifecycle.drawio)

### 5.2 群聊任务状态机（PM 调度）
Draw.io 源文件：[pm_task_state_machine.drawio](./pm_task_state_machine.drawio)

### 5.3 消息 kind 分类
| kind | 含义 | 渲染 |
|------|------|------|
| `message` | 普通用户/Agent 消息 | 气泡（可含产物卡） |
| `note` | PM 旁白（含 `meta.subtype`） | PM 卡片：plan_analysis/summary/decision/failure/rework/cutoff |
| `task_plan` | 派工单 | 侧栏 DAG（不进主聊天流） |
| `verdict` | PM 内部复盘对象 | 不作为持久化消息 `kind`；复盘结果通过 `note.meta.subtype=rework/summary/cutoff` 呈现 |
| `fallback` | 降级提示 | 顶部横幅（不进主聊天流） |

---

## 6. Agent 元数据定义

### 6.1 内置 Agent（`agents/registry.py::AgentMeta`）
| 字段 | 说明 |
|------|------|
| `name` / `avatar` / `description` | 身份（联系人列表可见） |
| `tags` | 能力标签（如 代码生成 / 代码审查 / 深度推理 / 中文对话）→ **PM 路由依据** |
| `provider` | vllm / anthropic / openai / claude_code / codex_cli / qwen / gemini_cli |
| `model` / `system_prompt` | 模型与角色 |
| `group_chain` | 是否参与群聊链式（legacy 降级用） |

内置成员：BugWe（代码生成）、Claude（深度推理/方案）、Codex（代码审查）、Claude Code / Codex CLI（本地编码）、Qwen（中文对话/翻译）、Orchestrator（协调器）。

### 6.2 自建 Agent（`models.py::CustomAgent`）
在内置字段基础上增加：
| 字段 | 说明 |
|------|------|
| `api_base` / `api_key` | 自定义 provider 凭据 |
| `command_path` / `working_dir` | CLI 类 Agent 的可执行路径与工作目录 |
| `tool_names` | **该 Agent 可用的工具子集**（null = 默认全集） |
| `enabled` | 是否启用 |

> 自建 Agent 当前 API/UI 可选 provider：`openai_compatible`、`anthropic`、`claude_code`、`codex_cli`、`gemini_cli`；本地 vLLM、DashScope/Qwen 等通过 `openai_compatible` 的 `api_base`/`model` 接入。内置 registry 仍保留 `vllm`、`openai`、`qwen` 等快捷 provider。

> 身份体系：每个 Agent 有独立头像、名称、简介、能力标签，在联系人列表与群成员中可见；标签同时是 Orchestrator 派活的语义依据。

---

## 7. 功能清单对照（spec §2）

| 需求 | 状态 |
|------|------|
| §2.1 会话管理（新建/置顶/归档/搜索/倒序） | ✅ |
| §2.1 单聊 / 群聊 @ / 自动分派 | ✅ |
| §2.1 富媒体（文本/代码/图片/附件/HTML/Diff/内联预览卡） | ✅ |
| §2.1 消息操作（回复/引用/重生成/复制/应用Diff/全屏） | ✅ |
| §2.1 上下文自动滚动 + Pin 锚点 | ✅ |
| §2.2 Orchestrator 拆解/分派/聚合汇报/容错 | ✅ |
| §2.3 统一 Adapter 层 | ✅ |
| §2.3 自建 Agent（prompt/标签/工具集） | ✅ |
| §2.3 Agent 身份体系 | ✅ |
| §2.4 内联预览（iframe/Markdown） | ✅ |
| §2.4 全屏工作区（抽屉编辑+预览） | ✅（双栏同屏为体验增强项） |
| §2.4 高级编辑（版本史/对话式局部改） | 🅿️ P2 |
| §2.5 部署发布 | 🅿️ P2 |
| §2.6 桌面/移动端 | 🅿️ P2 |

---

## 8. 非目标（P2，本阶段不做）
桌面端（Electron/Tauri）本地文件访问、移动端 H5/App、真实部署流水线（CI/CD、容器化）、对话式局部修改、PPT 动效浏览、产物版本历史回溯。

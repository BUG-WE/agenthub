# AgentHub 文档导航

本目录用于沉淀 AgentHub 的需求、架构、调度提示词、协作规则和 AI 协作记录。阅读顺序建议先看 Spec，再看 Skill 和 Rules，最后用 Log 追溯关键决策。

## 分类说明

- **Spec**：产品和技术规格，是需求、架构和调度方案的主要依据。
- **Skill**：运行时或开发期可复用的提示词、上下文拼装和调度技巧。
- **Rules**：给 AI / IDE / 协作者遵守的工程约束、协作边界和已知坑。
- **Log**：项目推进过程中的关键决策、问题修复和协作时间线。

## 产物清单

| 类别 | 产物 | 仓库路径 | 说明 |
| --- | --- | --- | --- |
| Spec | 需求规范 | `docs/project_require.md` | 官方需求（Source of Truth） |
| Spec | 调度器设计 | `docs/SCHEDULER_PM_DESIGN.md` | 决策树 / 上下文边界 / 状态闭环 / 流程图 |
| Spec | 调度器任务书 | `docs/SCHEDULER_PM_TASKBOOK.md` | 分阶段 PR 拆分 + DO/DON'T + 自验证 |
| Spec | 产品设计文档 | `docs/PRD.md` | 用户旅程 / 交互原型 / 消息状态机 / Agent 元数据 |
| Spec | 技术架构文档 | `docs/TECH_ARCHITECTURE.md` | 系统架构图 / 调度时序图 / Adapter 接口 / DB 设计 |
| Skill | 提示词库 | `docs/PROMPT_LIBRARY.md` | 运行时三段式调度 + 开发期 Codex 任务模板 + 调优教训 |
| Skill | 编译提示词 | `backend/services/pm/prompts/task_graph.py` | 第 1 段：编译 TaskGraph（定结构，不派人） |
| Skill | 路由提示词 | `backend/services/pm/prompts/router.py` | 第 2 段：按能力标签派人 |
| Skill | 复盘提示词 | `backend/services/pm/scheduler.py` | Verdict 复盘（done / rework） |
| Skill | Worker 上下文 | `backend/services/pm/executor.py` | `build_worker_prompt`：局部上下文拼装 |
| Rules | 协作规则+指南 | `CLAUDE.md` | 架构 / 命令 / 调度闭环 / DO/DON'T / 已知坑 |
| Rules | Cursor 规则 | `.cursorrules` | 精简硬规则 |
| Rules | 运行配置 | `.claude/` | Claude Code 配置（settings / launch） |
| Log | AI 协作记录 | `docs/AI_COLLAB_LOG.md` | 关键决策 / 踩坑修复 / 双 AI 分工与会话时间线 |

## 推荐阅读路线

1. 新人理解需求：`docs/project_require.md` -> `docs/PRD.md` -> `docs/TECH_ARCHITECTURE.md`
2. 开发调度器：`docs/SCHEDULER_PM_DESIGN.md` -> `docs/SCHEDULER_PM_TASKBOOK.md` -> `docs/PROMPT_LIBRARY.md`
3. 修改提示词：`docs/PROMPT_LIBRARY.md` -> `backend/services/pm/prompts/` -> `backend/services/pm/scheduler.py`
4. 开始协作开发：`CLAUDE.md` -> `.cursorrules` -> `docs/AI_COLLAB_LOG.md`

# AgentHub - 多 Agent 协作平台

飞书/微信风格的 IM 界面，支持与多个 AI Agent 单聊和群聊协作。

## 快速启动

### 后端

```bash
cd backend
pip install -r requirements.txt
export OPENAI_API_KEY=your-key-here
uvicorn main:app --reload --port 8000
```

### 前端

```bash
cd frontend
npm install
npm run dev
```

访问 http://localhost:3000

## 项目结构

```
agenthub/
├── frontend/              # React 前端
│   └── src/
│       ├── components/    # 聊天组件（会话列表、聊天面板、消息气泡）
│       └── artifacts/     # 产物展示组件（代码卡片、抽屉编辑器）
├── backend/               # FastAPI 后端
│   ├── routers/           # 路由（HTTP + WebSocket）
│   ├── adapters/          # 大模型接口适配
│   ├── services/          # 调度逻辑（单聊分发、群聊编排）
│   └── database.py        # SQLite 数据库
└── DEVELOPMENT_PLAN.md    # 开发计划
```

## 核心功能

- 单聊：消息直达 Agent，流式回复
- 群聊：@ 多个 Agent，Orchestrator 拆解任务后链式调度
- 产物卡片：代码/网页内联展示，右侧抽屉全屏编辑

## 群聊 PM 调度器

群聊调度由 `docs/SCHEDULER_PM_DESIGN.md` 和 `docs/SCHEDULER_PM_TASKBOOK.md` 定义。

- `AGENTHUB_USE_PM_SCHEDULER=true`：默认值，启用 PM 式 TaskPlan/Verdict 调度。
- `AGENTHUB_USE_PM_SCHEDULER=false`：显式关闭 PM 调度，保留 legacy 群聊链式调度。
- `AGENTHUB_PM_MAX_ROUNDS=3`：PM 在环返工轮数护栏，默认 3。

PM 调度消息通过 `ChatMessage.kind` 区分：`message`、`task_plan`、`note`、`fallback`。

# AgentHub - 多 Agent 协作平台

飞书/微信风格的 IM 界面，支持与多个 AI Agent 单聊和群聊协作。

## 下载后使用

### 1. 准备环境

- Python 3.11+（推荐 3.12）
- Node.js 18+
- 一个可用的大模型服务：OpenAI、DashScope、Anthropic，或本地 OpenAI-compatible / vLLM 服务

### 2. 克隆项目

```bash
git clone <your-repo-url>
cd agenthub
```

### 3. 安装后端依赖

Windows PowerShell：

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

macOS / Linux：

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

`backend/.env` 是可选配置文件，不创建也可以启动后端。用户可以进入页面后通过“添加联系人”分别配置每个 Agent 的 API Base、API Key、模型名称、系统提示词和可用工具。

如果希望给内置 Agent 或全局默认值预先配置环境变量，可以复制模板：

Windows PowerShell：

```powershell
Copy-Item .env.example .env
```

macOS / Linux：

```bash
cp .env.example .env
```

然后按需编辑 `backend/.env`。常用配置：

```env
OPENAI_API_KEY=your-openai-key
OPENAI_MODEL=gpt-4o

DASHSCOPE_API_KEY=your-dashscope-key
DASHSCOPE_MODEL=qwen-plus

ANTHROPIC_API_KEY=your-anthropic-key
ANTHROPIC_MODEL=claude-sonnet-4-5
```

如果使用本地或自建 OpenAI-compatible 服务，可以配置：

```env
VLLM_API_BASE=http://127.0.0.1:8001
VLLM_MODEL=your-model-name
```

`backend/.env` 不会被提交到 Git。首次启动时会自动在项目根目录生成本地 SQLite 数据库 `agenthub.db`。

### 4. 启动后端

确保当前目录是 `backend/`，并已激活虚拟环境：

```bash
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

后端接口默认在 `http://127.0.0.1:8000`。

### 5. 启动前端

另开一个终端：

```bash
cd frontend
npm install
npm run dev
```

访问 `http://localhost:3000`。前端开发服务器会把 `/api` 和 `/ws` 代理到 `http://127.0.0.1:8000`。

### 6. 添加联系人

进入页面后，可以在左侧入口或设置面板点击“添加联系人”：

- HTTP 模型：选择 `OpenAI-compatible` 或 `Anthropic Claude`，填写 API Base、API Key、模型名称。OpenAI-compatible 服务如果不需要鉴权，API Key 可以留空。
- CLI Agent：选择 `Claude Code CLI`、`Codex CLI` 或 `Gemini CLI`。这类 Agent 不需要配置 API Key，但需要本机已经安装并登录对应 CLI。
- 联系人配置会保存到本地 SQLite 数据库；不同联系人可以使用不同模型、密钥、命令路径、工作目录和系统提示词。

### 7. 可选：配置 CLI Agent 默认命令

CLI Agent 的“命令路径”可以留空。AgentHub 会按这个顺序解析命令：联系人自己的命令路径、页面里的运行时配置、`backend/.env` 环境变量、系统自动探测。

自动探测通常会尝试 `claude`、`codex`、`gemini` 这类系统 PATH 中的命令；如果探测失败，再在联系人详情里手动填写完整路径。

也可以通过 `backend/.env` 设置默认命令：

```env
CLAUDE_CODE_COMMAND=claude
CODEX_COMMAND=codex
GEMINI_COMMAND=gemini
AGENT_CLI_WORKDIR=
AGENT_CLI_TIMEOUT_SECONDS=180
```

## 常用命令

后端测试（Windows PowerShell）：

```powershell
backend\.venv\Scripts\python -m pytest backend\tests -q
```

后端测试（macOS / Linux）：

```bash
backend/.venv/bin/python -m pytest backend/tests -q
```

前端生产构建：

```bash
cd frontend
npm run build
```

构建产物在 `frontend/dist/`，默认不提交到 Git。

## 项目结构

```text
agenthub/
├── frontend/              # React 前端
│   └── src/
│       ├── components/    # 聊天组件（会话列表、聊天面板、消息气泡）
│       └── artifacts/     # 产物展示组件（代码卡片、抽屉编辑器）
├── backend/               # FastAPI 后端
│   ├── routers/           # 路由（HTTP + WebSocket）
│   ├── adapters/          # 大模型接口适配
│   ├── services/          # 调度逻辑（单聊分发、群聊编排）
│   ├── tests/             # 后端测试
│   └── database.py        # SQLite 初始化与连接
├── docs/                  # 产品、架构和调度文档
└── workspace/             # CLI Agent 默认工作区（生成内容默认忽略）
```

## 核心功能

- 单聊：消息直达 Agent，流式回复
- 群聊：@ 多个 Agent，Orchestrator 拆解任务后链式调度
- 产物卡片：代码/网页内联展示，右侧抽屉全屏编辑
- CLI Agent：支持通过 Claude Code、Codex CLI、Gemini CLI 等本地命令执行任务
- 上传附件：支持图片和常见文件作为消息上下文

## 群聊 PM 调度器

群聊调度由 `docs/SCHEDULER_PM_DESIGN.md` 和 `docs/SCHEDULER_PM_TASKBOOK.md` 定义。

- `AGENTHUB_USE_PM_SCHEDULER=true`：默认值，启用 PM 式 TaskPlan/Verdict 调度。
- `AGENTHUB_USE_PM_SCHEDULER=false`：显式关闭 PM 调度，保留 legacy 群聊链式调度。
- `AGENTHUB_PM_MAX_ROUNDS=3`：PM 在环返工轮数护栏，默认 3。

PM 调度消息通过 `ChatMessage.kind` 区分：`message`、`task_plan`、`note`、`fallback`。

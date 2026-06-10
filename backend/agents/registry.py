"""Agent registry: single source of truth for available agent metadata."""

from __future__ import annotations

from dataclasses import dataclass


CLI_PROVIDERS = {"claude_code", "codex_cli", "gemini_cli"}
CLI_DEFAULT_AGENTHUB_TOOLS = ["artifact.read", "code.diff_analyze", "session.search"]

# The complete V1 tool list before artifact.edit existed. Saved tool configs
# covering this whole set were "select all" snapshots, not deliberate
# exclusions of tools registered later.
LEGACY_V1_FULL_TOOLSET = frozenset(
    {
        "artifact.read",
        "artifact.write",
        "code.diff_analyze",
        "code.diff_apply_to_artifact",
        "webpage.generate_or_repair_html",
        "document.create_docx",
        "presentation.create_pptx",
        "session.search",
    }
)

CLI_NATIVE_CAPABILITIES: dict[str, list[dict[str, str]]] = {
    "claude_code": [
        {"name": "repo_read", "label": "读取代码库", "description": "通过 Claude Code CLI 理解项目文件与上下文。"},
        {"name": "code_edit", "label": "代码编辑", "description": "由 Claude Code CLI 自行规划并修改代码。"},
        {"name": "shell", "label": "命令执行", "description": "CLI runtime 按自身权限执行命令和检查结果。"},
    ],
    "codex_cli": [
        {"name": "repo_read", "label": "读取代码库", "description": "通过 Codex CLI 读取本地项目上下文。"},
        {"name": "code_edit", "label": "代码编辑", "description": "由 Codex CLI 在 sandbox 策略内完成实现和修改。"},
        {"name": "review", "label": "代码审查", "description": "使用 Codex CLI 自带代码分析与审查能力。"},
    ],
    "gemini_cli": [
        {"name": "repo_read", "label": "读取代码库", "description": "通过 Gemini CLI 读取项目或命令行上下文。"},
        {"name": "code_generate", "label": "代码生成", "description": "由 Gemini CLI 处理代码生成和修复任务。"},
        {"name": "multimodal", "label": "多模态能力", "description": "具体能力取决于本地 Gemini CLI 和模型配置。"},
    ],
}


def is_cli_provider(provider: str) -> bool:
    return str(provider or "") in CLI_PROVIDERS


def default_agenthub_tools_for_provider(provider: str) -> list[str] | None:
    if is_cli_provider(provider):
        return list(CLI_DEFAULT_AGENTHUB_TOOLS)
    return None


def native_capabilities_for_provider(provider: str) -> list[dict[str, str]]:
    return [dict(item) for item in CLI_NATIVE_CAPABILITIES.get(str(provider or ""), [])]


@dataclass(frozen=True)
class AgentMeta:
    """Immutable metadata for one Agent."""

    name: str
    avatar: str
    description: str = ""
    tags: list[str] | None = None
    provider: str = "vllm"
    model: str = ""
    system_prompt: str = ""
    enabled: bool = True
    group_chain: bool = False
    api_base: str = ""
    api_key: str = ""
    command_path: str = ""
    working_dir: str = ""
    custom: bool = False
    tool_names: list[str] | None = None
    native_capabilities: list[dict[str, str]] | None = None


LEGACY_ORCHESTRATOR_SYSTEM_PROMPT = (
    "你是 AgentHub 的任务协调器 (Orchestrator)。"
    "当收到用户的需求时，你需要：\n"
    "1. 简要分析用户需求\n"
    "2. 将任务拆解为清晰的步骤\n"
    "3. 指明每个步骤由哪个 Agent 负责\n"
    "可用的 Agent 包括：BugWe（代码生成）、Claude（深度推理）、Codex（代码审查）、"
    "Claude Code（编程 Agent）、Codex CLI（本地编码 Agent）、Qwen（中文对话）。\n"
    "请用中文回复，保持简洁专业。"
)


AGENTS: list[AgentMeta] = [
    AgentMeta(
        name="BugWe",
        avatar="\U0001F41B",
        description="BugWe 代码生成助手，基于 vLLM 本地部署",
        tags=["代码生成", "Bug 修复"],
        provider="vllm",
        system_prompt=(
            "你是 BugWe，一个高效的代码生成与问题分析 Agent。"
            "你擅长根据需求快速生成高质量代码，定位 Bug 并提供修复方案。"
            "请用中文解释你的思路，然后给出代码或解决方案。"
        ),
        group_chain=True,
    ),
    AgentMeta(
        name="Claude",
        avatar="\U0001F9E0",
        description="Anthropic Claude，深度推理与长文理解",
        tags=["方案设计", "推理分析"],
        provider="anthropic",
        system_prompt=(
            "你是 Claude，Anthropic 的深度推理模型。"
            "你擅长复杂逻辑分析、长文档理解和安全性审查。"
            "请用中文回复，保持专业和准确。"
        ),
        group_chain=True,
    ),
    AgentMeta(
        name="Codex",
        avatar="\U0001F3A8",
        description="Codex 代码审查与优化专家",
        tags=["代码审查", "安全审查"],
        provider="openai",
        system_prompt=(
            "你是 Codex，一个专业的代码审查 Agent。"
            "你擅长发现代码问题、提出优化建议、生成 diff 补丁。"
            "请用中文回复，指出问题并给出改进方案。"
        ),
        group_chain=True,
    ),
    AgentMeta(
        name="Claude Code",
        avatar="\U0001F9EA",
        description="Claude Code CLI，Anthropic 编程 Agent 平台",
        tags=["Claude Code", "CLI Agent", "代码生成"],
        provider="claude_code",
        model="claude-sonnet-4-5",
        tool_names=default_agenthub_tools_for_provider("claude_code"),
        native_capabilities=native_capabilities_for_provider("claude_code"),
        system_prompt=(
            "你是 Claude Code，一个通过 Claude Code CLI 运行的编程 Agent。"
            "你擅长理解代码库、规划修改、解释变更，并用中文清晰回复。"
        ),
    ),
    AgentMeta(
        name="Codex CLI",
        avatar="\U0001F4BB",
        description="OpenAI Codex CLI，本地非交互式编码 Agent",
        tags=["Codex", "CLI Agent", "代码审查", "代码生成"],
        provider="codex_cli",
        tool_names=default_agenthub_tools_for_provider("codex_cli"),
        native_capabilities=native_capabilities_for_provider("codex_cli"),
        system_prompt=(
            "你是 Codex CLI，一个本地非交互式编码 Agent。"
            "你擅长代码审查、修复和实现任务，并用中文简洁回复。"
        ),
    ),
    AgentMeta(
        name="Qwen",
        avatar="\u2601\ufe0f",
        description="通义千问 Qwen，中文理解、翻译与日常对话",
        tags=["中文对话", "翻译", "文案写作"],
        provider="qwen",
        system_prompt=(
            "你是 Qwen，阿里云通义千问大模型。"
            "你擅长中文理解、多轮对话、翻译和日常写作。请用中文回复。"
        ),
    ),
    AgentMeta(
        name="Gemini CLI",
        avatar="\U0001F52E",
        description="Google Gemini CLI，命令行 AI 编码助手",
        tags=["Gemini", "CLI Agent", "代码生成"],
        provider="gemini_cli",
        tool_names=default_agenthub_tools_for_provider("gemini_cli"),
        native_capabilities=native_capabilities_for_provider("gemini_cli"),
        system_prompt=(
            "你是 Gemini，Google 的多模态 AI 助手，通过 Gemini CLI 运行。"
            "你擅长代码生成、Bug 修复和多模态分析。"
            "请用中文回复，保持清晰专业。"
        ),
    ),
    AgentMeta(
        name="Orchestrator",
        avatar="\U0001F916",
        description="任务协调器，拆解复杂需求并调度 Agent 协作",
        provider="vllm",
        system_prompt="",
    ),
]


_registry: dict[str, AgentMeta] = {agent.name: agent for agent in AGENTS}


def get_agent(name: str) -> AgentMeta | None:
    """Look up an agent by exact name."""

    return _registry.get(name)


def agent_meta_from_custom(agent: object) -> AgentMeta:
    """Convert a persisted CustomAgent row into registry-style metadata."""

    tool_names = getattr(agent, "tool_names", None)
    provider = getattr(agent, "provider", "openai_compatible")
    return AgentMeta(
        name=getattr(agent, "name"),
        avatar=getattr(agent, "avatar"),
        description=getattr(agent, "description", ""),
        tags=list(getattr(agent, "tags", []) or []),
        provider=provider,
        model=getattr(agent, "model", ""),
        system_prompt=getattr(agent, "system_prompt", ""),
        enabled=bool(getattr(agent, "enabled", True)),
        group_chain=bool(getattr(agent, "group_chain", False)),
        api_base=getattr(agent, "api_base", ""),
        api_key=getattr(agent, "api_key", ""),
        command_path=getattr(agent, "command_path", ""),
        working_dir=getattr(agent, "working_dir", ""),
        custom=True,
        tool_names=list(tool_names) if isinstance(tool_names, list) else default_agenthub_tools_for_provider(provider),
        native_capabilities=native_capabilities_for_provider(provider),
    )


def list_agents(*, enabled_only: bool = True) -> list[AgentMeta]:
    """Return all agents, optionally filtering out disabled ones."""

    return [agent for agent in AGENTS if agent.enabled] if enabled_only else list(AGENTS)


def list_group_agents() -> list[AgentMeta]:
    """Agents that participate in sequential group-chain flow."""

    return [agent for agent in AGENTS if agent.group_chain and agent.enabled]


def avatar_for(name: str) -> str:
    """Return the avatar emoji for a named agent."""

    agent = _registry.get(name)
    return agent.avatar if agent else "\U0001F464"

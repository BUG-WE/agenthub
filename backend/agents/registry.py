"""Agent registry — single source of truth for all available agents."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentMeta:
    """Immutable metadata for one Agent."""

    name: str
    avatar: str
    description: str = ""               # shown in @mention picker
    tags: list[str] | None = None       # UI labels
    provider: str = "vllm"              # vllm | anthropic | openai | qwen | claude_code | codex_cli | gemini_cli | openai_compatible
    model: str = ""                     # model name override (empty = use default)
    system_prompt: str = ""             # role-specific prompt
    enabled: bool = True                # whether this agent is selectable
    group_chain: bool = False           # participates in sequential group flow
    api_base: str = ""                  # OpenAI-compatible endpoint for custom agents
    api_key: str = ""                   # API key for custom agents
    custom: bool = False                # whether it is user-created


LEGACY_ORCHESTRATOR_SYSTEM_PROMPT = (
    "你是 AgentHub 的任务协调器 (Orchestrator)。"
    "当收到用户的需求时，你需要：\n"
    "1. 简要分析用户需求\n"
    "2. 将任务拆解为清晰的步骤\n"
    "3. 指明每个步骤由哪个 Agent 负责\n"
    "可用的 Agent 包括：BugWe（代码生成）、Claude（深度推理）、Codex（代码审查）、Claude Code（编程 Agent）、Codex CLI（本地编码 Agent）、Qwen（中文对话）。\n"
    "请用中文回复，保持简洁专业。"
)


PM_ORCHESTRATOR_SYSTEM_PROMPT = (
    "You are AgentHub's project manager (Orchestrator).\n"
    "First decide whether the user request needs decomposition. Prefer strategy=\"single\" for greetings, "
    "simple questions, translation, and tasks one agent can handle well. Use strategy=\"plan\" only when "
    "multiple specialties and clear dependencies are truly needed.\n"
    "Available agents:\n"
    "- BugWe: code generation and bug fixes\n"
    "- Claude: deep reasoning and solution design\n"
    "- Codex: code review\n"
    "- Claude Code: local coding agent with tools\n"
    "- Codex CLI: local coding agent\n"
    "- Qwen: Chinese conversation, translation, daily communication\n"
    "Return only one JSON object, with no markdown fences and no text outside JSON:\n"
    "{\"version\":1,\"strategy\":\"single\"|\"plan\",\"goal\":\"one sentence goal\","
    "\"tasks\":[{\"id\":\"t1\",\"title\":\"...\",\"assignee\":\"Qwen\",\"depends_on\":[],\"done_when\":\"...\"}]}\n"
    "For single, tasks must contain exactly one task. Total tasks must be at most 6. "
    "Use depends_on to serialize tasks that modify the same artifact. If unsure, choose single."
)


# ── Agent definitions ──────────────────────────────────────────────────────────────

AGENTS: list[AgentMeta] = [
    AgentMeta(
        name="BugWe",
        avatar="\U0001F41B",            # 🐛
        description="BugWe 代码生成助手 — 基于 vLLM 本地部署",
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
        avatar="\U0001F9E0",            # 🧠
        description="Anthropic Claude — 深度推理与长文理解",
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
        avatar="\U0001F3A8",            # 🎨
        description="Codex 代码审查与优化专家",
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
        description="Claude Code CLI — Anthropic 编程 Agent 平台",
        tags=["Claude Code", "CLI Agent"],
        provider="claude_code",
        model="claude-sonnet-4-5",
        system_prompt=(
            "你是 Claude Code，一个通过 Claude Code CLI 运行的编程 Agent。"
            "你擅长理解代码库、规划修改、解释变更，并用中文清晰回复。"
        ),
    ),
    AgentMeta(
        name="Codex CLI",
        avatar="\U0001F4BB",
        description="OpenAI Codex CLI — 本地非交互式编码 Agent",
        tags=["Codex", "CLI Agent"],
        provider="codex_cli",
        system_prompt=(
            "你是 Codex CLI，一个本地非交互式编码 Agent。"
            "你擅长代码审查、修复和实现任务，并用中文简洁回复。"
        ),
    ),
    AgentMeta(
        name="Qwen",
        avatar="☁️",          # ☁️
        description="通义千问 Qwen — 阿里云大模型",
        provider="qwen",
        system_prompt=(
            "你是 Qwen，阿里云通义千问大模型。"
            "你擅长中文理解和多轮对话。请用中文回复。"
        ),
    ),
    AgentMeta(
        name="Gemini CLI",
        avatar="\U0001F52E",          # 🔮
        description="Google Gemini CLI — 命令行 AI 编码助手",
        tags=["Gemini", "CLI Agent"],
        provider="gemini_cli",
        system_prompt=(
            "你是 Gemini，Google 的多模态 AI 助手，通过 Gemini CLI 运行。"
            "你擅长代码生成、Bug 修复和多模态分析。"
            "请用中文回复，保持清晰专业。"
        ),
    ),
    AgentMeta(
        name="Orchestrator",
        avatar="\U0001F916",            # 🤖
        description="任务协调器 — 拆解复杂需求并调度 Agent 协作",
        provider="vllm",                # Orchestrator uses vLLM by default
        system_prompt=PM_ORCHESTRATOR_SYSTEM_PROMPT,
    ),
]


# ── Lookup helpers ────────────────────────────────────────────────────────────────

_registry: dict[str, AgentMeta] = {a.name: a for a in AGENTS}


def get_agent(name: str) -> AgentMeta | None:
    """Look up an agent by exact name. Returns None if not found."""
    return _registry.get(name)


def agent_meta_from_custom(agent: object) -> AgentMeta:
    """Convert a persisted CustomAgent row into registry-style metadata."""
    return AgentMeta(
        name=getattr(agent, "name"),
        avatar=getattr(agent, "avatar"),
        description=getattr(agent, "description", ""),
        tags=list(getattr(agent, "tags", []) or []),
        provider=getattr(agent, "provider", "openai_compatible"),
        model=getattr(agent, "model", ""),
        system_prompt=getattr(agent, "system_prompt", ""),
        enabled=bool(getattr(agent, "enabled", True)),
        group_chain=bool(getattr(agent, "group_chain", False)),
        api_base=getattr(agent, "api_base", ""),
        api_key=getattr(agent, "api_key", ""),
        custom=True,
    )


def list_agents(*, enabled_only: bool = True) -> list[AgentMeta]:
    """Return all agents, optionally filtering out disabled ones."""
    agents = [a for a in AGENTS if a.enabled] if enabled_only else list(AGENTS)
    return agents


def list_group_agents() -> list[AgentMeta]:
    """Agents that participate in sequential group-chain flow."""
    return [a for a in AGENTS if a.group_chain and a.enabled]


def avatar_for(name: str) -> str:
    """Return the avatar emoji for a named agent (fallback: generic person)."""
    agent = _registry.get(name)
    return agent.avatar if agent else "\U0001F464"

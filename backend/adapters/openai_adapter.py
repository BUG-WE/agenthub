from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any


def _latest_user_prompt(messages: list[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, dict):
            content = message.get("content")
            if content:
                return str(content)
        content = getattr(message, "content", None)
        if content:
            return str(content)
    return ""


def _chunk_text(text: str, size: int = 32) -> list[str]:
    if not text:
        return []
    return [text[index : index + size] for index in range(0, len(text), size)]


def build_mock_response(messages: list[Any], model_name: str) -> dict[str, Any]:
    prompt = _latest_user_prompt(messages)

    if model_name == "Orchestrator":
        return {
            "text": (
                "I will coordinate the task in three steps:\n"
                "1. Break down the user request into deliverables.\n"
                "2. Ask Claude Code to draft the UI scaffold.\n"
                "3. Ask Codex to refine the implementation and prepare a deployment diff.\n"
            ),
            "task_status": {
                "steps": [
                    {"name": "Task breakdown", "status": "success"},
                    {"name": "Dispatch Claude Code", "status": "success"},
                    {"name": "Dispatch Codex", "status": "success"},
                    {"name": "Finalize summary", "status": "success"},
                ]
            },
            "artifact": None,
            "deployment": None,
        }

    if model_name == "Claude Code":
        code = (
            'import React from "react";\n\n'
            "export default function AgentHubPreview() {\n"
            '  const agents = ["Orchestrator", "Claude Code", "Codex"];\n\n'
            "  return (\n"
            '    <section className="agenthub-preview">\n'
            "      <header>\n"
            "        <h1>AgentHub</h1>\n"
            "        <p>Multi-agent collaboration workspace.</p>\n"
            "      </header>\n"
            "      <ul>\n"
            "        {agents.map((agent) => (\n"
            "          <li key={agent}>{agent}</li>\n"
            "        ))}\n"
            "      </ul>\n"
            "    </section>\n"
            "  );\n"
            "}\n"
        )
        return {
            "text": code,
            "task_status": None,
            "artifact": {
                "type": "code",
                "title": "AgentHubPreview.tsx",
                "code": code,
            },
            "deployment": None,
        }

    if model_name == "Codex":
        diff = (
            "--- a/src/components/AgentHubPreview.tsx\n"
            "+++ b/src/components/AgentHubPreview.tsx\n"
            "@@ -1,8 +1,13 @@\n"
            ' import React from "react";\n'
            " \n"
            " export default function AgentHubPreview() {\n"
            "-  return <div className=\"panel\">AgentHub</div>;\n"
            "+  return (\n"
            '+    <div className="panel panel--success">\n'
            "+      <span>AgentHub deployment preview ready</span>\n"
            "+    </div>\n"
            "+  );\n"
            " }\n"
            "\n"
            "@@ -18,6 +23,9 @@\n"
            " .panel {\n"
            "   display: grid;\n"
            "   gap: 16px;\n"
            "+  border-color: rgba(34, 197, 94, 0.3);\n"
            "+  box-shadow: 0 12px 28px rgba(34, 197, 94, 0.18);\n"
            "+  background: linear-gradient(180deg, #f0fdf4 0%, #ffffff 100%);\n"
            " }\n"
        )
        return {
            "text": diff,
            "task_status": None,
            "artifact": {
                "type": "diff",
                "title": "agenthub-preview.diff",
                "code": diff,
            },
            "deployment": {
                "url": "https://preview.agenthub.local/live",
                "status": "online",
            },
        }

    return {
        "text": f"Mock response from {model_name}: {prompt}\n",
        "task_status": None,
        "artifact": None,
        "deployment": None,
    }


async def call_llm_stream(messages: list[Any], model_name: str) -> AsyncIterator[str]:
    bundle = build_mock_response(messages, model_name)
    for chunk in _chunk_text(bundle["text"]):
        await asyncio.sleep(0.025)
        yield chunk

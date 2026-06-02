from __future__ import annotations

import json
from typing import Any


def build_agent_roster(profiles: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for profile in profiles:
        name = str(profile.get("name") or "").strip()
        if not name:
            continue
        tags = [str(tag).strip() for tag in list(profile.get("tags") or []) if str(tag).strip()]
        tag_text = ", ".join(tags) if tags else "none"
        description = str(profile.get("description") or "").strip()
        line = f"- {name} [tags: {tag_text}]"
        if description:
            line += f" - {description}"
        lines.append(line)
    return "\n".join(lines) if lines else "- (none) [tags: none]"


def build_router_system_prompt(available_profiles: list[dict[str, Any]]) -> str:
    roster = build_agent_roster(available_profiles)
    names = ", ".join(sorted(str(profile.get("name")) for profile in available_profiles if profile.get("name"))) or "(none)"
    return (
        "You are AgentHub's PM router. You receive a TaskGraph that already defines strategy, steps, and dependencies. "
        "Your only job is to assign each step to the best current group member.\n"
        f"Current group member profiles:\n{roster}\n"
        f"Allowed assignee names: {names}.\n"
        "Routing rules: match each step to the member whose tags best fit the step kind and title. "
        "Review/audit/check steps should be assigned to a different member than the producer they depend on when possible. "
        "Never change step ids, titles, depends_on, done_when, strategy, or goal. Never assign an agent outside the listed members.\n"
        "Return only one TaskPlan JSON object, with no markdown fences and no text outside JSON:\n"
        "{\"version\":1,\"strategy\":\"single\"|\"plan\",\"goal\":\"same goal\","
        "\"tasks\":[{\"id\":\"t1\",\"title\":\"same title\",\"assignee\":\"one listed member\","
        "\"depends_on\":[],\"done_when\":\"same done_when\"}]}"
    )


def build_router_messages(task_graph_payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "role": "user",
            "sender": "User",
            "content": (
                "Route this TaskGraph to current group members. Preserve every dependency exactly.\n"
                f"TaskGraph JSON:\n{json.dumps(task_graph_payload, ensure_ascii=False)}"
            ),
        }
    ]

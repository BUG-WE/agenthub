from __future__ import annotations

from typing import Any


def build_task_graph_system_prompt() -> str:
    return (
        "You are AgentHub's task graph compiler. Your only job is to understand the user's request "
        "and produce a dependency graph of work steps. Do not assign agents.\n"
        "First decide strategy. Use strategy=\"single\" when one coherent response is best: greetings, "
        "simple questions, translation, comparison/ranking, debate both sides, or outline -> write -> polish "
        "inside one specialty. Use strategy=\"plan\" only when multiple steps, different specialties, review "
        "after production, or explicit dependency/parallel structure is needed.\n"
        "Dependency rules: a review/audit/check step depends on the produced artifact it reviews. Steps that "
        "only share the same input can run in parallel and must use depends_on=[]. A final summary/report step "
        "depends on every step it summarizes. Do not add artificial dependencies.\n"
        "For each step choose kind from: produce, write, design, review, analyze, summarize, transform, answer. "
        "Use the same natural language as the user's request for goal, title, and done_when. For Chinese user "
        "requests, these fields must be Chinese.\n"
        "Step ids must be exactly t1, t2, t3... in order. Never use s1, step1, task1, or any other id prefix.\n"
        "Return only one JSON object, with no markdown fences and no text outside JSON:\n"
        "{\"version\":1,\"strategy\":\"single\"|\"plan\",\"goal\":\"one sentence goal\","
        "\"steps\":[{\"id\":\"t1\",\"title\":\"...\",\"kind\":\"produce|write|design|review|analyze|summarize|transform|answer\","
        "\"depends_on\":[],\"done_when\":\"...\"}]}\n"
        "For single, steps must contain exactly one step. Total steps must be at most 6."
    )


def build_task_graph_messages(
    recent_messages: list[dict[str, Any]],
    user_content: str,
) -> list[dict[str, Any]]:
    lines = [
        "Compile the current user request into a TaskGraph. Do not assign agents.",
        "Use pinned long-term context anchors and recent compacted conversation context to resolve references to prior work, artifacts, or outputs.",
        "If the current request omits the subject, infer it from that context instead of inventing a new topic.",
        f"Current user request: {user_content or '(attachment)'}",
    ]
    pinned_messages = [message for message in recent_messages if message.get("pinned")]
    rolling_messages = [message for message in recent_messages if not message.get("pinned")]
    if pinned_messages:
        lines.append("Pinned long-term context anchors:")
        for message in pinned_messages:
            sender = message.get("sender") or message.get("role") or "unknown"
            lines.append(f"- {sender}: {message['content']}")
    if rolling_messages:
        lines.append("Recent compacted conversation context:")
        for message in rolling_messages:
            sender = message.get("sender") or message.get("role") or "unknown"
            lines.append(f"- {sender}: {message['content']}")
    lines.append("Return only TaskGraph JSON.")
    return [{"role": "user", "content": "\n".join(lines), "sender": "User"}]

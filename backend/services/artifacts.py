from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any


ARTIFACT_SYSTEM_PROMPT = """AgentHub artifact protocol — read carefully.

WHEN TO EMIT AN ARTIFACT
Only when you are producing a deliverable file: source code, an HTML page, a
unified diff, or a downloadable text file. Plain Q&A (descriptions,
explanations, advice, image analysis) must be answered as normal text — do
NOT wrap natural-language answers in an artifact block.

HOW TO EMIT AN ARTIFACT
Use a fenced code block whose info-string is `agenthub-artifact` with a JSON
payload. Allowed `type` values: `code`, `diff`, `html`, `file`. Example:

```agenthub-artifact
{"type":"html","title":"Preview","filename":"index.html","language":"html","code":"<!doctype html>..."}
```

For multiple artifacts use `{"artifacts":[...]}` inside the same fence. Keep a
short human-readable summary OUTSIDE the fence so the user sees context.

WHAT THE `[AgentHub artifact context]` MARKER MEANS
The system may inject a block beginning with `[AgentHub artifact context]`
followed by JSON into the conversation history. That is READ-ONLY context for
you — it represents the current working version of a previously generated
artifact. Treat it as authoritative when the user asks for follow-up edits.
NEVER emit this marker yourself in your reply — it is system-only syntax.

For follow-up edits, keep the original artifact `filename` and `id` unless the
user explicitly asks for a new file or separate version.
Follow-up edit requests are deliverable-file requests: your reply MUST include
either a precise unified-diff tool call that updates the existing artifact, or
the complete updated artifact block. For small edits, prefer a unified diff
patch tool call so AgentHub can show accurate live +/− line counts. Do not
answer only with a changelog, instructions to copy/save/open code, or "see
below" without an artifact update.
If the artifact context is truncated and includes `read_hint`, you MUST call
the `artifact.read` tool first and wait for the tool result before editing.
Do not reconstruct an artifact from `content_preview`.
User-facing summaries should describe the result, not implementation
mechanics. Do not mention internal tool names, patch failures, diff fallback,
retries, or "failed diff" unless the user explicitly asks for debugging
details. If the requested change is already present, say it is already present
and offer a concrete incremental option such as changing placement, styling,
copy, behavior, or adding another entry point. When you mention a filename in
prose, it must match the artifact `filename` exactly.

Default: answer in plain text. Only reach for an artifact when the user
clearly wants a file or runnable code."""


@dataclass(slots=True)
class ParsedAgentOutput:
    content: str
    artifact: dict[str, Any] | None
    deployment: dict[str, Any] | None
    reasoning: str = ""  # chain-of-thought captured from <think>…</think> tags
    thinking: bool = False  # True when an unclosed <think> is still mid-stream


@dataclass(slots=True)
class StreamedAgentOutput:
    content: str
    task_status: dict[str, Any] | None = None
    artifact_hint: dict[str, Any] | None = None


# Reasoning models (Qwen3, DeepSeek R1, etc.) wrap their chain-of-thought in
# `<think>…</think>` tags. We strip those before showing the message body and
# expose the inner text as a separate field the UI can render as a collapsible
# "thinking" panel — same UX as Claude desktop / ChatGPT o1.
_THINK_SPLIT_RE = re.compile(r"(<think>|</think>)")


def extract_thinking(raw: str) -> tuple[str, str, bool]:
    """Split text into (reasoning, visible_content, is_thinking_now).

    Handles three flavours of reasoning-tag emission:

    1. Standard pair:  ``<think>…</think>body``
    2. Mid-stream:     ``<think>…still thinking`` (unclosed at the tail)
    3. **Implicit open**: ``…</think>body`` — Qwen3 ``enable_thinking`` and
       similar templates pre-emit ``<think>`` inside the chat template so the
       model only outputs the closing tag when it switches to the answer. We
       virtually prepend ``<think>`` at position 0 so the same split logic
       applies.

    Multiple pairs are concatenated. Visible fragments keep internal newlines.
    """
    text = raw or ""
    if "<think>" not in text and "</think>" not in text:
        return "", text, False

    first_close = text.find("</think>")
    first_open = text.find("<think>")
    if first_close >= 0 and (first_open < 0 or first_close < first_open):
        # Closing tag appears before any opening tag → implicit open at start.
        text = "<think>" + text

    parts = _THINK_SPLIT_RE.split(text)
    inside = False
    reasoning_parts: list[str] = []
    visible_parts: list[str] = []
    for part in parts:
        if part == "<think>":
            inside = True
            continue
        if part == "</think>":
            inside = False
            continue
        if inside:
            reasoning_parts.append(part)
        else:
            visible_parts.append(part)
    reasoning = "\n\n".join(p.strip() for p in reasoning_parts if p.strip())
    visible = "".join(visible_parts).strip()
    return reasoning, visible, inside


_FENCE_RE = re.compile(r"```(?P<header>[^\n`]*)\n(?P<body>.*?)```", re.DOTALL)
_TOOL_BRACKET_RE = re.compile(
    r"\[\s*agenthub-tool-call\s*\](?P<body>.*?)\[\s*/\s*agenthub-tool-call\s*\]",
    re.DOTALL | re.IGNORECASE,
)

_LEAKED_MARKER = "[AgentHub artifact context]"
_ARTIFACT_CONTEXT_INLINE_LIMIT = 2400


def _find_leaked_context_blocks(content: str) -> list[tuple[int, int, str]]:
    """Locate every echoed `[AgentHub artifact context]` block in ``content``.

    Returns a list of ``(start, end, json_body)`` tuples. The end index is
    exclusive — the slice ``content[start:end]`` covers the marker plus the
    JSON payload (and any wrapping code fence). Brace-balanced scanning is
    used so nested arrays/objects do not truncate the match early.
    """
    blocks: list[tuple[int, int, str]] = []
    cursor = 0
    while True:
        marker_at = content.find(_LEAKED_MARKER, cursor)
        if marker_at < 0:
            break
        scan = marker_at + len(_LEAKED_MARKER)
        # Skip whitespace and an optional opening code fence.
        while scan < len(content) and content[scan] in " \t\r\n":
            scan += 1
        fence_close = -1
        if content.startswith("```", scan):
            # Walk past the info string + newline to reach the JSON body.
            newline = content.find("\n", scan + 3)
            if newline < 0:
                cursor = scan + 3
                continue
            scan = newline + 1
            fence_close = content.find("```", scan)
        # Find the opening brace of the JSON object.
        brace_at = content.find("{", scan)
        if brace_at < 0 or (fence_close >= 0 and brace_at > fence_close):
            cursor = scan
            continue
        end_at = _scan_balanced_braces(content, brace_at)
        if end_at < 0:
            cursor = scan
            continue
        json_body = content[brace_at:end_at]
        block_end = end_at
        if fence_close >= end_at:
            block_end = fence_close + 3
        block_start = marker_at
        # If the marker sits inside a wrapping code fence (` ```\n[AgentHub...]\n... ``` `),
        # extend the start back so the opening fence disappears too — otherwise
        # the user sees an empty fence in the cleaned message.
        if fence_close < 0:
            preceding = content[max(0, marker_at - 16):marker_at]
            if "```" in preceding:
                opening_fence_at = content.rfind("```", 0, marker_at)
                # Verify the closing of the same wrap comes after the JSON.
                closing_fence_at = content.find("```", end_at)
                if opening_fence_at >= 0 and closing_fence_at >= 0:
                    # Walk back over the newline separating fence and marker.
                    block_start = opening_fence_at
                    block_end = closing_fence_at + 3
        blocks.append((block_start, block_end, json_body))
        cursor = block_end
    return blocks


def _scan_balanced_braces(text: str, start: int) -> int:
    """Return the index just past the matching ``}`` for the ``{`` at ``start``.

    Respects JSON string literals (and escaped quotes inside them) so braces
    appearing in string content do not confuse the balance counter. Returns
    -1 if the braces are not balanced before EOF.
    """
    depth = 0
    in_string = False
    escape = False
    i = start
    while i < len(text):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
        i += 1
    return -1


def parse_agent_output(raw_content: str) -> ParsedAgentOutput:
    """Split an agent response into visible text and inline artifact payloads."""
    reasoning, visible, _ = extract_thinking(raw_content or "")
    content = visible
    items: list[dict[str, Any]] = []
    deployments: list[dict[str, Any]] = []
    consumed: list[tuple[int, int]] = []
    incomplete_artifact = False

    # Some LLMs echo `[AgentHub artifact context]` from the prompt back into
    # their reply. Strip those blocks early; if the embedded JSON happens to be
    # a valid artifact payload, salvage it before discarding.
    for start, end, json_body in _find_leaked_context_blocks(content):
        payload = _load_json_payload(json_body)
        if payload is not None:
            parsed_items, parsed_deployments = _artifacts_from_payload(payload)
            for item in parsed_items:
                # Only salvage artifacts that look genuinely deliverable —
                # ignore "image_description.txt"-style wrappers around plain
                # text, which the LLM should have just answered inline.
                if _is_meaningful_artifact(item):
                    item.setdefault("id", f"artifact-{len(items) + 1}")
                    items.append(item)
            for deployment in parsed_deployments:
                deployments.append(deployment)
        consumed.append((start, end))

    for start, end, header, body, closed in _iter_stream_fences(content):
        body = body.strip("\n")
        parsed_items, parsed_deployments = _artifacts_from_fence(header, body)
        if parsed_items or parsed_deployments:
            for item in parsed_items:
                item.setdefault("id", f"artifact-{len(items) + 1}")
                items.append(item)
            deployments.extend(parsed_deployments)
            consumed.append((start, end))
            continue

        if _language_from_header(header) in {"agenthub-artifact", "agenthub"}:
            # A model can stop in the middle of a JSON artifact block. Streaming
            # hides that payload while it is arriving; final parsing must also
            # remove it so users do not see raw JSON/HTML when generation is
            # truncated before the closing fence or closing brace.
            consumed.append((start, end))
            incomplete_artifact = incomplete_artifact or not closed or bool(body.strip())

    if not any(item.get("type") == "diff" for item in items):
        raw_diff = _extract_raw_diff(content)
        if raw_diff is not None:
            diff_text, span = raw_diff
            items.append(
                {
                    "id": f"artifact-{len(items) + 1}",
                    "type": "diff",
                    "title": _title_from_diff(diff_text),
                    "filename": _filename_from_diff(diff_text),
                    "language": "diff",
                    "code": diff_text,
                    **_diff_line_stats(diff_text),
                }
            )
            consumed.append(span)

    cleaned = _remove_spans(content, consumed).strip()
    artifact = _bundle_artifacts(items)
    deployment = _select_deployment(deployments, items)
    if artifact and not cleaned:
        cleaned = _artifact_ready_message(artifact)
    elif incomplete_artifact and not artifact:
        warning = "产物输出被截断，未能生成预览。请重试或缩短内容。"
        cleaned = f"{cleaned}\n\n{warning}".strip() if cleaned else warning

    return ParsedAgentOutput(
        content=cleaned,
        artifact=artifact,
        deployment=deployment,
        reasoning=reasoning,
    )


def stream_agent_output(visible_content: str) -> StreamedAgentOutput:
    """Return the body that is safe to show while the model is still streaming.

    Artifact payloads can be very large, especially HTML pages and unified
    diffs. During streaming we hide those fenced/raw payloads and expose a
    lightweight status card instead; the final parser still receives the raw
    text and turns it into a real artifact once generation completes.
    """
    content = visible_content or ""
    consumed: list[tuple[int, int]] = []
    hint: dict[str, Any] | None = None

    for start, end, header, body, _closed in _iter_stream_fences(content):
        candidate = _artifact_hint_from_stream_fence(header, body)
        if not candidate:
            continue
        consumed.append((start, end))
        hint = hint or candidate

    for start, end, body in _iter_tool_call_brackets(content):
        candidate = _tool_call_hint_from_json_text(body)
        if not candidate:
            continue
        consumed.append((start, end))
        hint = hint or candidate

    if hint is None:
        raw_diff = _stream_raw_diff_span(content)
        if raw_diff is not None:
            start, end = raw_diff
            consumed.append((start, end))
            diff_text = content[start:end]
            hint = {
                "type": "diff",
                "title": _title_from_diff(diff_text),
                "filename": _filename_from_diff(diff_text),
                "action": "正在修改",
                **_diff_line_stats(diff_text),
            }

    if not consumed:
        return StreamedAgentOutput(content=content.strip(), task_status=None)

    cleaned = _remove_spans(content, consumed).strip()
    hint = _merge_artifact_hint_with_context(hint or {}, cleaned)
    return StreamedAgentOutput(
        content=cleaned,
        task_status=_artifact_generation_status(hint),
        artifact_hint=hint,
    )


def _is_meaningful_artifact(item: dict[str, Any]) -> bool:
    """Filter out artifact wrappers that are really just plain text answers.

    The LLM occasionally takes a Q&A answer and shoves it into a `file` artifact
    with type=text. Those are noise — the answer should live in the message
    body, not behind a download chip. Heuristic: a `file` whose language is
    `text`/empty AND whose filename ends in `.txt` and whose content has no
    obvious file structure is treated as a fake artifact.
    """
    if item.get("type") != "file":
        return True
    filename = str(item.get("filename") or "").lower()
    language = str(item.get("language") or "").lower()
    if language in {"", "text", "plain", "txt"} and (filename.endswith(".txt") or not filename):
        body = str(item.get("content") or item.get("code") or "")
        if not body.strip():
            return False
        # If it looks like a structured file (config / code / table), keep it.
        if any(token in body for token in ("def ", "function ", "class ", "<html", "{\n", "import ")):
            return True
        return False
    return True


def _artifact_generation_status(hint: dict[str, Any]) -> dict[str, Any]:
    artifact_type = (hint.get("type") or "artifact").strip().lower()
    filename = (hint.get("filename") or hint.get("title") or "").strip()
    action = (hint.get("action") or "").strip()
    if not action:
        action = "正在修改" if artifact_type == "diff" else "正在创建"
    additions = _safe_int(hint.get("additions"))
    deletions = _safe_int(hint.get("deletions"))
    show_stats = bool(hint.get("showStats") or artifact_type == "diff")
    labels = {
        "html": "正在生成网页文件",
        "diff": "正在生成 Diff",
        "code": "正在生成源码文件",
        "file": "正在生成文件",
    }
    name = labels.get(artifact_type, "正在生成产物")
    if filename:
        name = f"{name}：{filename}"
    return {
        "kind": "artifact_generation",
        "artifactType": artifact_type,
        "action": action,
        "filename": filename,
        "additions": additions,
        "deletions": deletions,
        "showStats": show_stats,
        "steps": [{"name": name, "status": "processing"}],
    }


def _merge_artifact_hint_with_context(hint: dict[str, Any], context: str) -> dict[str, Any]:
    next_hint = dict(hint)
    filename = str(next_hint.get("filename") or "").strip()
    if not filename:
        filename = _filename_hint_from_context(context)
        if filename:
            next_hint["filename"] = filename

    artifact_type = str(next_hint.get("type") or "").strip().lower()
    if filename and artifact_type in {"", "artifact"}:
        inferred = _infer_type_from_filename(filename)
        if inferred:
            next_hint["type"] = inferred
    return next_hint


def _filename_hint_from_context(context: str) -> str:
    known_extensions = {"html", "htm", "diff", "patch", *_CODE_EXTENSIONS}
    pattern = re.compile(
        r"`(?P<quoted>[^`\s]+\.[A-Za-z0-9]{1,10})`|"
        r"(?<![\w./\\-])(?P<plain>[\w./\\-]+\.[A-Za-z0-9]{1,10})(?![\w./\\-])"
    )
    for match in pattern.finditer(context or ""):
        candidate = (match.group("quoted") or match.group("plain") or "").strip()
        candidate = candidate.strip(".,;:!?，。；：！？、()[]{}<>\"'")
        ext = candidate.rsplit(".", 1)[-1].lower() if "." in candidate else ""
        if ext in known_extensions:
            return candidate.replace("\\", "/").rsplit("/", 1)[-1]
    return ""


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _created_line_stats(body: str) -> dict[str, int]:
    return {"additions": len((body or "").splitlines()), "deletions": 0}


def _diff_line_stats(diff_text: str) -> dict[str, int]:
    additions = 0
    deletions = 0
    for line in (diff_text or "").splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return {"additions": additions, "deletions": deletions}


def _iter_stream_fences(content: str) -> list[tuple[int, int, str, str, bool]]:
    """Find complete and currently-open fenced blocks in streamed content."""
    fences: list[tuple[int, int, str, str, bool]] = []
    cursor = 0
    while True:
        start = content.find("```", cursor)
        if start < 0:
            break
        header_start = start + 3
        newline = content.find("\n", header_start)
        if newline < 0:
            header = content[header_start:].strip()
            fences.append((start, len(content), header, "", False))
            break

        header = content[header_start:newline].strip()
        body_start = newline + 1
        close = content.find("```", body_start)
        if close < 0:
            fences.append((start, len(content), header, content[body_start:], False))
            break

        fences.append((start, close + 3, header, content[body_start:close].strip("\n"), True))
        cursor = close + 3
    return fences


def _iter_tool_call_brackets(content: str) -> list[tuple[int, int, str]]:
    return [(match.start(), match.end(), match.group("body")) for match in _TOOL_BRACKET_RE.finditer(content or "")]


def _artifact_hint_from_stream_fence(header: str, body: str) -> dict[str, Any] | None:
    language = _language_from_header(header)
    if language == "agenthub-tool-call":
        return _tool_call_hint_from_json_text(body)

    if language in {"agenthub-artifact", "agenthub"}:
        payload = _load_json_payload(body)
        items, _deployments = _artifacts_from_payload(payload) if payload is not None else ([], [])
        item = next((candidate for candidate in items if _is_meaningful_artifact(candidate)), None)
        if item:
            body = str(item.get("code") or item.get("content") or "")
            stats = _diff_line_stats(body) if item.get("type") == "diff" else _created_line_stats(body)
            return {
                "type": str(item.get("type") or "artifact"),
                "title": str(item.get("title") or ""),
                "filename": str(item.get("filename") or ""),
                "action": "正在修改" if item.get("type") == "diff" else "正在创建",
                "body": body,
                **stats,
            }
        partial = _partial_artifact_hint_from_json_text(body)
        if partial:
            return partial
        return {"type": "artifact", "title": "", "filename": "", "additions": 0, "deletions": 0}

    if language in {"html", "htm"}:
        return {
            "type": "html",
            "title": _header_value(header, "title") or _header_value(header, "filename") or "HTML Preview",
            "filename": _header_value(header, "filename") or _header_value(header, "file") or "index.html",
            "action": "正在创建",
            "body": body,
            **_created_line_stats(body),
        }

    if language in {"diff", "patch"}:
        return {
            "type": "diff",
            "title": _header_value(header, "title") or _title_from_diff(body),
            "filename": _header_value(header, "filename") or _header_value(header, "file") or _filename_from_diff(body),
            "action": "正在修改",
            "body": body,
            **_diff_line_stats(body),
        }

    if language and language not in {"text", "txt", "plain"}:
        filename = _header_value(header, "filename") or _header_value(header, "file")
        title = _header_value(header, "title")
        if filename or title:
            return {
                "type": _infer_type_from_filename(filename) or "code",
                "title": title or filename,
                "filename": filename,
                "action": "正在创建",
                "body": body,
                **_created_line_stats(body),
            }

    return None


def _tool_call_hint_from_json_text(body: str) -> dict[str, Any] | None:
    text = body or ""
    if not text.strip():
        return {"type": "artifact", "title": "", "filename": "", "additions": 0, "deletions": 0}

    payload = _load_json_payload(text)
    if isinstance(payload, list):
        candidate = next((item for item in payload if isinstance(item, dict)), None)
    elif isinstance(payload, dict) and isinstance(payload.get("tools"), list):
        candidate = next((item for item in payload["tools"] if isinstance(item, dict)), None)
    elif isinstance(payload, dict):
        candidate = payload
    else:
        candidate = None

    if isinstance(candidate, dict):
        tool_name = str(candidate.get("tool") or candidate.get("name") or "").strip()
        args = candidate.get("arguments") or candidate.get("args") or {}
        if isinstance(args, dict):
            return _tool_arguments_hint(tool_name, args)

    return _partial_tool_call_hint_from_json_text(text)


def _tool_arguments_hint(tool_name: str, args: dict[str, Any]) -> dict[str, Any] | None:
    name = tool_name.strip()
    artifact_type = str(args.get("type") or args.get("kind") or "").strip().lower()
    if artifact_type in {"preview", "web", "webpage", "website"}:
        artifact_type = "html"
    elif artifact_type in {"artifact", "snippet"}:
        artifact_type = "code"
    filename = str(args.get("filename") or args.get("target_filename") or args.get("file") or args.get("path") or "").strip()
    title = str(args.get("title") or "").strip()
    language = str(args.get("language") or args.get("lang") or "").strip().lower()
    code = _first_text_value(args, "code", "content", "html", "diff", "body", "text")

    inferred = _infer_type_from_filename(filename)
    if not artifact_type:
        if name in {"webpage.generate_or_repair_html"} or language in {"html", "htm"}:
            artifact_type = "html"
        elif name in {"code.diff_analyze", "code.diff_apply_to_artifact"}:
            artifact_type = "diff"
        elif inferred:
            artifact_type = inferred
        elif language:
            artifact_type = "code"
        else:
            artifact_type = "artifact"

    if inferred == "html" or _looks_like_html(code):
        artifact_type = "html"
    elif inferred == "diff":
        artifact_type = "diff"

    stats = _diff_line_stats(code or "") if artifact_type == "diff" else _created_line_stats(code or "")
    return {
        "type": artifact_type,
        "title": title,
        "filename": filename,
        "action": "正在修改" if name in {"artifact.write", "code.diff_apply_to_artifact"} or artifact_type == "diff" else "正在创建",
        "body": code or "",
        **stats,
    }


def _partial_tool_call_hint_from_json_text(text: str) -> dict[str, Any] | None:
    filename = _json_string_field(text, "filename") or _json_string_field(text, "target_filename") or _json_string_field(text, "file") or ""
    tool_name = _json_string_field(text, "tool") or _json_string_field(text, "name") or ""
    artifact_type = _json_string_field(text, "type") or _json_string_field(text, "kind") or ""
    if artifact_type in {"preview", "web", "webpage", "website"}:
        artifact_type = "html"
    elif artifact_type in {"artifact", "snippet"}:
        artifact_type = "code"
    code = (
        _json_string_field(text, "code")
        or _json_string_field(text, "content")
        or _json_string_field(text, "html")
        or _json_string_field(text, "diff")
        or _json_string_field(text, "body")
        or ""
    )
    inferred = _infer_type_from_filename(filename)
    if not artifact_type:
        if inferred:
            artifact_type = inferred
        elif tool_name == "webpage.generate_or_repair_html":
            artifact_type = "html"
        elif tool_name in {"code.diff_analyze", "code.diff_apply_to_artifact"}:
            artifact_type = "diff"
        else:
            artifact_type = "artifact"
    if inferred == "html" or _looks_like_html(code):
        artifact_type = "html"
    stats = _diff_line_stats(code) if artifact_type == "diff" else _created_line_stats(code)
    return {
        "type": artifact_type,
        "title": _json_string_field(text, "title") or "",
        "filename": filename,
        "action": "正在修改" if tool_name in {"artifact.write", "code.diff_apply_to_artifact"} or artifact_type == "diff" else "正在创建",
        "body": code,
        **stats,
    }


def _first_text_value(mapping: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = mapping.get(key)
        if value is None:
            continue
        text = str(value)
        if text.strip():
            return text
    return ""


def _partial_artifact_hint_from_json_text(body: str) -> dict[str, Any] | None:
    text = body or ""
    if not text.strip():
        return {"type": "artifact", "title": "", "filename": "", "additions": 0, "deletions": 0}

    artifact_type = _json_string_field(text, "type") or _json_string_field(text, "kind") or ""
    if artifact_type in {"preview", "web", "webpage", "website"}:
        artifact_type = "html"
    elif artifact_type in {"artifact", "snippet"}:
        artifact_type = "code"
    elif artifact_type in {"attachment", "download"}:
        artifact_type = "file"

    filename = _json_string_field(text, "filename") or _json_string_field(text, "file") or _json_string_field(text, "path") or ""
    title = _json_string_field(text, "title") or ""
    language = (_json_string_field(text, "language") or _json_string_field(text, "lang") or "").lower()
    code = _json_string_field(text, "code")
    if code is None:
        code = _json_string_field(text, "content")
    if code is None:
        code = _json_string_field(text, "text")
    if code is None:
        code = _json_string_field(text, "diff")
    if code is None:
        code = _json_string_field(text, "html")

    inferred = _infer_type_from_filename(filename)
    if not artifact_type:
        if inferred:
            artifact_type = inferred
        elif language in {"html", "htm"}:
            artifact_type = "html"
        elif language in {"diff", "patch"}:
            artifact_type = "diff"
        elif language:
            artifact_type = "code"
        else:
            artifact_type = "artifact"

    if artifact_type == "artifact" and code:
        if _looks_like_html(code):
            artifact_type = "html"
        elif code.lstrip().startswith(("--- ", "diff --git ")):
            artifact_type = "diff"

    stats = _diff_line_stats(code or "") if artifact_type == "diff" else _created_line_stats(code or "")
    return {
        "type": artifact_type,
        "title": title,
        "filename": filename,
        "action": "正在修改" if artifact_type == "diff" else "正在创建",
        "body": code or "",
        **stats,
    }


def _json_string_field(text: str, key: str) -> str | None:
    match = re.search(rf'"{re.escape(key)}"\s*:\s*"', text)
    if not match:
        return None

    start = match.end()
    chars: list[str] = []
    escaped = False
    i = start
    while i < len(text):
        ch = text[i]
        if escaped:
            chars.append("\\" + ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == '"':
            break
        else:
            chars.append(ch)
        i += 1

    raw = "".join(chars)
    try:
        return json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        return raw.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\\\", "\\")


def _stream_raw_diff_span(content: str) -> tuple[int, int] | None:
    """Return a raw unified-diff span even while the diff is still incomplete."""
    lines = content.splitlines(keepends=True)
    offsets: list[int] = []
    cursor = 0
    for line in lines:
        offsets.append(cursor)
        cursor += len(line)

    for index, line in enumerate(lines):
        if line.startswith("diff --git ") or line.startswith("--- "):
            return offsets[index], len(content)
    return None


def artifact_context_for_prompt(artifact: dict[str, Any] | None, deployment: dict[str, Any] | None = None) -> str:
    if not artifact and not deployment:
        return ""

    payload: dict[str, Any] = {}
    if artifact:
        payload["artifacts"] = [_artifact_prompt_payload(item) for item in _iter_artifact_items(artifact)]
    if deployment:
        payload["deployment"] = {
            key: value
            for key, value in deployment.items()
            if key in {"url", "status", "artifactId", "artifactTitle", "inline"} and value is not None
        }

    return "[AgentHub artifact context]\n" + json.dumps(payload, ensure_ascii=False, indent=2)


def content_with_artifact_context(content: str, artifact: dict[str, Any] | None, deployment: dict[str, Any] | None = None) -> str:
    artifact_context = artifact_context_for_prompt(artifact, deployment)
    if not artifact_context:
        return content
    visible_content = (content or "").strip()
    return f"{visible_content}\n\n{artifact_context}".strip()


def _artifacts_from_fence(header: str, body: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    language = _language_from_header(header)
    if language in {"agenthub-artifact", "agenthub"}:
        payload = _load_json_payload(body)
        if payload is None:
            return [], []
        return _artifacts_from_payload(payload)

    if language in {"diff", "patch"}:
        return [
            {
                "type": "diff",
                "title": _header_value(header, "title") or _title_from_diff(body),
                "filename": _header_value(header, "filename") or _header_value(header, "file") or _filename_from_diff(body),
                "language": "diff",
                "code": body,
                **_diff_line_stats(body),
            }
        ], []

    if language in {"html", "htm"}:
        title = _header_value(header, "title") or _header_value(header, "filename") or "HTML Preview"
        filename = _header_value(header, "filename") or _header_value(header, "file") or "index.html"
        return [
            {
                "type": "html",
                "title": title,
                "filename": filename,
                "language": "html",
                "code": body,
                **_created_line_stats(body),
            }
        ], []

    if language and language not in {"text", "txt", "plain"}:
        filename = _header_value(header, "filename") or _header_value(header, "file")
        title = _header_value(header, "title")
        if not filename and not title:
            return [], []
        return [
            {
                "type": "code",
                "title": title or filename or f"{language} snippet",
                "filename": filename or "",
                "language": language,
                "code": body,
                **_created_line_stats(body),
            }
        ], []

    return [], []


def _artifacts_from_payload(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    artifacts: list[dict[str, Any]] = []
    deployments: list[dict[str, Any]] = []

    if isinstance(payload, list):
        candidates = payload
    elif isinstance(payload, dict):
        candidates = payload.get("artifacts") or payload.get("items") or [payload]
        deployment = _normalize_deployment(payload.get("deployment"))
        if deployment:
            deployments.append(deployment)
    else:
        return [], []

    if isinstance(candidates, dict):
        candidates = [candidates]

    for candidate in candidates:
        artifact = _normalize_artifact(candidate)
        if artifact:
            artifacts.append(artifact)
        if isinstance(candidate, dict):
            deployment = _normalize_deployment(candidate.get("deployment"))
            if deployment:
                deployments.append(deployment)

    return artifacts, deployments


_CODE_EXTENSIONS = {
    "py", "js", "jsx", "ts", "tsx", "mjs", "cjs",
    "java", "kt", "scala", "groovy",
    "c", "h", "cc", "cpp", "hpp", "cxx",
    "go", "rs", "rb", "php", "swift", "m", "mm",
    "cs", "fs", "vb",
    "sh", "bash", "zsh", "ps1", "bat", "cmd",
    "css", "scss", "sass", "less",
    "json", "xml", "yaml", "yml", "toml", "ini", "conf",
    "sql", "graphql", "gql",
    "vue", "svelte", "astro",
    "md", "markdown", "rst",
    "dockerfile", "makefile",
}


def _infer_type_from_filename(filename: str) -> str:
    if not filename:
        return ""
    name = filename.strip().lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else name
    if ext in {"html", "htm", "xhtml"}:
        return "html"
    if ext in {"diff", "patch"}:
        return "diff"
    if ext in _CODE_EXTENSIONS:
        return "code"
    return ""


def _looks_like_html(text: str) -> bool:
    head = (text or "")[:512].lstrip().lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<body" in head


def _normalize_artifact(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None

    artifact_type = str(value.get("type") or value.get("kind") or "").strip().lower()
    if artifact_type in {"artifact", "snippet"}:
        artifact_type = "code"
    if artifact_type in {"preview", "web", "webpage", "website"}:
        artifact_type = "html"
    if artifact_type in {"attachment", "download"}:
        artifact_type = "file"

    code = _first_text(value, "code", "content", "text", "diff", "html", "data")
    filename = str(value.get("filename") or value.get("file") or value.get("path") or "").strip()
    language = str(value.get("language") or value.get("lang") or "").strip().lower()

    inferred = _infer_type_from_filename(filename)

    # Upgrade misclassified "file" artifacts when the filename or content clearly
    # signals a richer type. Agents often default to file=true when wrapping
    # HTML/diff content and lose the inline preview otherwise.
    if artifact_type == "file":
        if inferred in {"html", "diff"}:
            artifact_type = inferred
        elif language in {"html", "htm"} or _looks_like_html(code):
            artifact_type = "html"
        elif language in {"diff", "patch"}:
            artifact_type = "diff"

    if not artifact_type:
        if language in {"html", "htm"} or inferred == "html" or "html" in value or _looks_like_html(code):
            artifact_type = "html"
        elif language in {"diff", "patch"} or inferred == "diff" or "diff" in value:
            artifact_type = "diff"
        elif inferred == "code" or language:
            artifact_type = "code"
        elif filename:
            artifact_type = "file"
        elif code:
            artifact_type = "code"

    if artifact_type not in {"code", "diff", "html", "file"}:
        return None

    if not code and artifact_type != "file":
        return None

    title = str(value.get("title") or filename or _default_title(artifact_type)).strip()
    artifact: dict[str, Any] = {
        "type": artifact_type,
        "title": title,
        "filename": filename,
        "language": language or _default_language(artifact_type, filename),
    }

    if value.get("id"):
        artifact["id"] = str(value["id"])
    if value.get("mimeType") or value.get("mime_type"):
        artifact["mimeType"] = str(value.get("mimeType") or value.get("mime_type"))
    if value.get("encoding"):
        artifact["encoding"] = str(value["encoding"])

    if artifact_type == "file":
        artifact["content"] = code
        artifact["code"] = code
    else:
        artifact["code"] = code

    stats = _diff_line_stats(code) if artifact_type == "diff" else _created_line_stats(code)
    supplied_stats = value.get("stats")
    if isinstance(supplied_stats, dict):
        if "additions" in supplied_stats:
            stats["additions"] = _safe_int(supplied_stats.get("additions"))
        if "deletions" in supplied_stats:
            stats["deletions"] = _safe_int(supplied_stats.get("deletions"))
    if "additions" in value:
        stats["additions"] = _safe_int(value.get("additions"))
    if "deletions" in value:
        stats["deletions"] = _safe_int(value.get("deletions"))
    artifact.update(stats)
    if value.get("changeType") or value.get("change_type"):
        artifact["changeType"] = str(value.get("changeType") or value.get("change_type"))

    return artifact


def _normalize_deployment(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    deployment = {
        key: value.get(key)
        for key in ("url", "status", "artifactId", "artifactTitle", "inline")
        if value.get(key) is not None
    }
    artifact = _normalize_artifact(value.get("artifact"))
    if artifact:
        deployment["artifact"] = artifact
    return deployment or None


def _select_deployment(deployments: list[dict[str, Any]], artifacts: list[dict[str, Any]]) -> dict[str, Any] | None:
    if deployments:
        return deployments[0]

    html_artifact = next((item for item in artifacts if item.get("type") == "html"), None)
    if not html_artifact:
        return None
    return {
        "status": "ready",
        "inline": True,
        "artifactId": html_artifact.get("id"),
        "artifactTitle": html_artifact.get("title"),
        "artifact": html_artifact,
    }


def _artifact_ready_message(artifact: dict[str, Any]) -> str:
    items = _iter_artifact_items(artifact)
    names = []
    for item in items:
        name = str(item.get("filename") or item.get("title") or "").strip()
        if name:
            names.append(name)
    verb = "已更新" if any(str(item.get("changeType") or "") == "modified" for item in items) else "已生成"
    if not names:
        return f"{verb}可预览产物，点击卡片查看。"
    if len(names) == 1:
        return f"{verb}产物 {names[0]}，点击卡片即可预览。"
    listed = "、".join(names[:3]) + ("等" if len(names) > 3 else "")
    return f"{verb} {len(names)} 个产物（{listed}），点击卡片即可预览。"


def _bundle_artifacts(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not items:
        return None
    if len(items) == 1:
        return items[0]
    return {
        "type": "collection",
        "title": f"{len(items)} artifacts",
        "items": items,
    }


def _iter_artifact_items(artifact: dict[str, Any]) -> list[dict[str, Any]]:
    if artifact.get("type") == "collection" and isinstance(artifact.get("items"), list):
        return [item for item in artifact["items"] if isinstance(item, dict)]
    return [artifact]


def _artifact_prompt_payload(artifact: dict[str, Any]) -> dict[str, Any]:
    payload = {
        key: artifact.get(key)
        for key in ("id", "type", "title", "filename", "language", "mimeType", "encoding")
        if artifact.get(key)
    }
    body = artifact.get("code") if artifact.get("code") is not None else artifact.get("content")
    if body:
        text = str(body)
        payload["size_chars"] = len(text)
        payload["line_count"] = len(text.splitlines())
        if len(text) <= _ARTIFACT_CONTEXT_INLINE_LIMIT and str(artifact.get("encoding") or "").lower() != "base64":
            payload["content"] = text
        else:
            payload["content_preview"] = _clip_prompt_text(text, _ARTIFACT_CONTEXT_INLINE_LIMIT)
            payload["content_truncated"] = True
            payload["read_hint"] = {
                "tool": "artifact.read",
                "arguments": {
                    "artifact_id": artifact.get("id"),
                    "mode": "auto",
                },
            }
    return payload


def _clip_prompt_text(value: str, limit: int) -> str:
    return value if len(value) <= limit else f"{value[:limit].rstrip()}..."


def _load_json_payload(body: str) -> Any | None:
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


def _language_from_header(header: str) -> str:
    return header.strip().split(maxsplit=1)[0].lower() if header.strip() else ""


def _header_value(header: str, key: str) -> str:
    match = re.search(rf"(?:^|\s){re.escape(key)}=(?P<quote>['\"]?)(?P<value>.*?)(?P=quote)(?:\s|$)", header)
    if not match:
        return ""
    return match.group("value").strip()


def _first_text(value: dict[str, Any], *keys: str) -> str:
    for key in keys:
        candidate = value.get(key)
        if candidate is None:
            continue
        if isinstance(candidate, str):
            return candidate
        return json.dumps(candidate, ensure_ascii=False)
    return ""


def _default_title(artifact_type: str) -> str:
    return {
        "code": "Code Artifact",
        "diff": "Code Diff",
        "html": "HTML Preview",
        "file": "File Attachment",
    }.get(artifact_type, "Artifact")


def _default_language(artifact_type: str, filename: str) -> str:
    if artifact_type == "diff":
        return "diff"
    if artifact_type == "html":
        return "html"
    if filename and "." in filename:
        return filename.rsplit(".", 1)[-1].lower()
    return ""


def _extract_raw_diff(content: str) -> tuple[str, tuple[int, int]] | None:
    lines = content.splitlines(keepends=True)
    offsets: list[int] = []
    cursor = 0
    for line in lines:
        offsets.append(cursor)
        cursor += len(line)

    start_index = None
    for index, line in enumerate(lines):
        if line.startswith("diff --git ") or line.startswith("--- "):
            start_index = index
            break
    if start_index is None:
        return None

    diff_text = "".join(lines[start_index:]).strip()
    if "+++" not in diff_text or "@@" not in diff_text:
        return None
    return diff_text, (offsets[start_index], len(content))


def _title_from_diff(diff_text: str) -> str:
    filename = _filename_from_diff(diff_text)
    return f"{filename}.diff" if filename and not filename.endswith(".diff") else (filename or "Code Diff")


def _filename_from_diff(diff_text: str) -> str:
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            candidate = line[4:].strip()
            if candidate.startswith("b/"):
                candidate = candidate[2:]
            return candidate
        if line.startswith("diff --git "):
            parts = line.split()
            if len(parts) >= 4:
                candidate = parts[3]
                return candidate[2:] if candidate.startswith("b/") else candidate
    return ""


def _remove_spans(content: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return content
    pieces: list[str] = []
    cursor = 0
    for start, end in sorted(spans):
        pieces.append(content[cursor:start])
        cursor = max(cursor, end)
    pieces.append(content[cursor:])
    cleaned = "".join(pieces)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned

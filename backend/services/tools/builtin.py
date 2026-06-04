from __future__ import annotations

import base64
import difflib
import html
import io
import json
import re
import zipfile
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select

from ...models import ChatMessage
from ..patches import apply_file_diff, hunk_result_to_dict, parse_unified_diff
from .core import ToolContext, ToolDefinition, ToolPermission, ToolRegistry, ToolResult


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="artifact.read",
            description="Read an artifact from the current AgentHub session.",
            permission=ToolPermission.READ,
            parameters_schema={
                "type": "object",
                "properties": {
                    "message_id": {"type": "integer"},
                    "artifact_id": {"type": "string"},
                    "filename": {"type": "string"},
                    "latest": {"type": "boolean", "default": True},
                },
                "additionalProperties": False,
            },
        ),
        artifact_read,
    )
    registry.register(
        ToolDefinition(
            name="artifact.write",
            description="Create a session-scoped artifact without touching local repository files.",
            permission=ToolPermission.WRITE_SESSION,
            parameters_schema={
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["code", "html", "file", "diff"]},
                    "title": {"type": "string"},
                    "filename": {"type": "string"},
                    "language": {"type": "string"},
                    "content": {"type": "string"},
                    "code": {"type": "string"},
                    "mimeType": {"type": "string"},
                    "encoding": {"type": "string"},
                },
                "required": ["type"],
                "additionalProperties": False,
            },
        ),
        artifact_write,
    )
    registry.register(
        ToolDefinition(
            name="code.diff_analyze",
            description="Parse a unified diff and return files, hunks, and add/delete statistics.",
            permission=ToolPermission.READ,
            parameters_schema={
                "type": "object",
                "properties": {"diff": {"type": "string"}},
                "required": ["diff"],
                "additionalProperties": False,
            },
        ),
        diff_analyze,
    )
    registry.register(
        ToolDefinition(
            name="code.diff_apply_to_artifact",
            description="Apply a unified diff to an artifact or supplied base text inside the current session.",
            permission=ToolPermission.WRITE_SESSION,
            parameters_schema={
                "type": "object",
                "properties": {
                    "diff": {"type": "string"},
                    "base_text": {"type": "string"},
                    "base_message_id": {"type": "integer"},
                    "base_artifact_id": {"type": "string"},
                    "target_filename": {"type": "string"},
                    "offset_tolerance": {"type": "integer", "default": 3},
                },
                "required": ["diff"],
                "additionalProperties": False,
            },
        ),
        diff_apply_to_artifact,
    )
    registry.register(
        ToolDefinition(
            name="webpage.generate_or_repair_html",
            description="Create or repair an HTML page artifact and return an inline preview deployment.",
            permission=ToolPermission.WRITE_SESSION,
            parameters_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "html": {"type": "string"},
                    "body": {"type": "string"},
                    "css": {"type": "string"},
                    "script": {"type": "string"},
                    "filename": {"type": "string"},
                },
                "additionalProperties": False,
            },
        ),
        webpage_generate_or_repair_html,
    )
    registry.register(
        ToolDefinition(
            name="document.create_docx",
            description="Generate a DOCX file artifact from Markdown or structured blocks.",
            permission=ToolPermission.WRITE_SESSION,
            parameters_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "markdown": {"type": "string"},
                    "blocks": {"type": "array", "items": {"type": "object"}},
                    "filename": {"type": "string"},
                },
                "additionalProperties": False,
            },
        ),
        create_docx,
    )
    registry.register(
        ToolDefinition(
            name="presentation.create_pptx",
            description="Generate a PPTX file artifact from slide JSON or a Markdown outline.",
            permission=ToolPermission.WRITE_SESSION,
            parameters_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "markdown": {"type": "string"},
                    "slides": {"type": "array", "items": {"type": "object"}},
                    "filename": {"type": "string"},
                },
                "additionalProperties": False,
            },
        ),
        create_pptx,
    )
    registry.register(
        ToolDefinition(
            name="session.search",
            description="Search current session messages and artifact summaries.",
            permission=ToolPermission.READ,
            parameters_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 8},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        ),
        session_search,
    )
    return registry


async def artifact_read(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    artifact_id = str(args.get("artifact_id") or "").strip()
    message = await _find_artifact_by_id(context, artifact_id) if artifact_id else None
    if message is None:
        message = await _find_artifact_message(context, args)
    if message is None:
        return ToolResult(ok=False, content="No matching artifact found.", error="artifact not found")
    artifact = _pick_artifact(message.artifact, args.get("artifact_id"), args.get("filename"))
    if artifact is None:
        return ToolResult(ok=False, content="No matching artifact found.", error="artifact not found")
    body = _artifact_body(artifact)
    payload = {key: artifact.get(key) for key in ("id", "type", "title", "filename", "language", "mimeType", "encoding") if artifact.get(key)}
    payload["message_id"] = message.id
    payload["content"] = body
    return ToolResult(
        ok=True,
        content=f"Read artifact {payload.get('filename') or payload.get('title') or payload.get('id')}.",
        data=payload,
    )


async def artifact_write(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    artifact = _normalize_artifact_args(args)
    if not _artifact_body(artifact).strip():
        return ToolResult(
            ok=False,
            content="Artifact content is required. Pass the file body in `content` or `code`.",
            error="artifact content required",
        )
    await _apply_existing_artifact_delta(context, artifact)
    deployment = _deployment_for(artifact)
    return ToolResult(
        ok=True,
        content=f"Created {artifact.get('type')} artifact {artifact.get('filename') or artifact.get('title')}.",
        artifact=artifact,
        deployment=deployment,
        data={"artifact": _artifact_public_meta(artifact)},
    )


async def diff_analyze(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    diff_text = str(args.get("diff") or "")
    files = parse_unified_diff(diff_text)
    if not files:
        return ToolResult(ok=False, content="Diff payload could not be parsed.", error="invalid diff")

    items: list[dict[str, Any]] = []
    additions = 0
    deletions = 0
    for file_diff in files:
        file_additions = 0
        file_deletions = 0
        hunks = []
        for hunk in file_diff.hunks:
            h_additions = sum(1 for line in hunk.lines if line.startswith("+"))
            h_deletions = sum(1 for line in hunk.lines if line.startswith("-"))
            file_additions += h_additions
            file_deletions += h_deletions
            hunks.append(
                {
                    "header": hunk.header,
                    "oldStart": hunk.old_start,
                    "oldCount": hunk.old_count,
                    "newStart": hunk.new_start,
                    "newCount": hunk.new_count,
                    "additions": h_additions,
                    "deletions": h_deletions,
                }
            )
        additions += file_additions
        deletions += file_deletions
        items.append(
            {
                "oldPath": file_diff.old_path,
                "newPath": file_diff.new_path,
                "hunks": hunks,
                "additions": file_additions,
                "deletions": file_deletions,
            }
        )
    return ToolResult(
        ok=True,
        content=f"Parsed {len(items)} file(s), +{additions}/-{deletions}.",
        data={"files": items, "additions": additions, "deletions": deletions},
    )


async def diff_apply_to_artifact(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    diff_text = str(args.get("diff") or "")
    files = parse_unified_diff(diff_text)
    if not files:
        direct_artifact = _direct_artifact_from_invalid_diff_args(args, diff_text)
        if direct_artifact is not None:
            deployment = _deployment_for(direct_artifact)
            return ToolResult(
                ok=True,
                content=(
                    f"Created {direct_artifact.get('type')} artifact "
                    f"{direct_artifact.get('filename') or direct_artifact.get('title')} from direct file content."
                ),
                artifact=direct_artifact,
                deployment=deployment,
                data={"status": "created_from_direct_content", "artifact": _artifact_public_meta(direct_artifact)},
            )
        return ToolResult(ok=False, content="Diff payload could not be parsed.", error="invalid diff")
    if not any(file_diff.hunks for file_diff in files):
        return ToolResult(ok=False, content="Diff payload has no unified diff hunks.", error="invalid diff")
    file_diff = files[0]
    base_text = args.get("base_text")
    base_artifact: dict[str, Any] | None = None
    base_message_id: int | None = None
    if base_text is None:
        lookup_args = {
            "message_id": args.get("base_message_id"),
            "artifact_id": args.get("base_artifact_id"),
            "filename": args.get("target_filename") or file_diff.new_path or file_diff.old_path,
        }
        message = await _find_artifact_message(context, lookup_args)
        if message is not None:
            base_artifact = _pick_artifact(message.artifact, lookup_args.get("artifact_id"), lookup_args.get("filename"))
            base_message_id = message.id
            if base_artifact is not None:
                base_text = _artifact_body(base_artifact)
    if base_text is None:
        return ToolResult(ok=False, content="No base artifact found for diff.", error="base artifact not found")

    result = apply_file_diff(str(base_text), file_diff, offset_tolerance=int(args.get("offset_tolerance") or 3))
    data = {
        "status": "applied" if result.fully_applied else ("partial" if result.successful_hunks else "conflict"),
        "targetFilename": args.get("target_filename") or file_diff.new_path or file_diff.old_path,
        "successfulHunks": [hunk_result_to_dict(item) for item in result.successful_hunks],
        "failedHunks": [hunk_result_to_dict(item) for item in result.failed_hunks],
        "rejText": result.rej_text,
        "baseMessageId": base_message_id,
    }
    if not result.fully_applied:
        return ToolResult(
            ok=False,
            content=f"Patch did not fully apply: {len(result.failed_hunks)} failed hunk(s).",
            data=data,
            error="patch conflict",
        )

    artifact = {
        "id": _artifact_id("patched"),
        "type": (base_artifact or {}).get("type") or "code",
        "title": f"{(base_artifact or {}).get('title') or data['targetFilename'] or 'patched'} (patched)",
        "filename": (base_artifact or {}).get("filename") or data["targetFilename"] or "patched.txt",
        "language": (base_artifact or {}).get("language") or "",
        "code": result.patched_text,
        "changeType": "modified",
        **_file_diff_stats(file_diff),
    }
    if (base_artifact or {}).get("mimeType"):
        artifact["mimeType"] = base_artifact["mimeType"]
    data["additions"] = artifact["additions"]
    data["deletions"] = artifact["deletions"]
    data["patchedArtifact"] = _artifact_public_meta(artifact)
    return ToolResult(
        ok=True,
        content=f"Applied {len(result.successful_hunks)} hunk(s) to {artifact['filename']}.",
        data=data,
        artifact=artifact,
        deployment=_deployment_for(artifact),
    )


async def webpage_generate_or_repair_html(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    title = str(args.get("title") or "HTML Preview").strip() or "HTML Preview"
    filename = _safe_filename(args.get("filename") or "index.html", "index.html")
    if not filename.lower().endswith((".html", ".htm")):
        filename = f"{filename.rsplit('.', 1)[0]}.html"
    raw_html = str(args.get("html") or "").strip()
    if not raw_html:
        body = _sanitize_html_fragment(str(args.get("body") or ""))
        css = str(args.get("css") or "")
        script = str(args.get("script") or "")
        raw_html = _render_html_document(title, body, css, script)
    repaired = _repair_html(raw_html, title)
    artifact = {
        "id": _artifact_id("html"),
        "type": "html",
        "title": title,
        "filename": filename,
        "language": "html",
        "code": repaired,
        "changeType": "created",
        **_created_line_stats(repaired),
    }
    return ToolResult(
        ok=True,
        content=f"Generated HTML artifact {filename}.",
        data={"artifact": _artifact_public_meta(artifact)},
        artifact=artifact,
        deployment=_deployment_for(artifact),
    )


async def create_docx(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    title = str(args.get("title") or "Document").strip() or "Document"
    filename = _safe_filename(args.get("filename") or f"{_slug(title)}.docx", "document.docx")
    if not filename.lower().endswith(".docx"):
        filename = f"{filename.rsplit('.', 1)[0]}.docx"
    markdown = str(args.get("markdown") or "")
    blocks = args.get("blocks") if isinstance(args.get("blocks"), list) else _markdown_to_blocks(markdown or title)
    data = _docx_bytes(title, blocks)
    artifact = {
        "id": _artifact_id("docx"),
        "type": "file",
        "title": title,
        "filename": filename,
        "language": "docx",
        "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "encoding": "base64",
        "content": base64.b64encode(data).decode("ascii"),
        "code": base64.b64encode(data).decode("ascii"),
        "changeType": "created",
        "additions": 0,
        "deletions": 0,
        "sizeBytes": len(data),
    }
    return ToolResult(ok=True, content=f"Generated DOCX artifact {filename}.", artifact=artifact, data={"bytes": len(data)})


async def create_pptx(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    title = str(args.get("title") or "Presentation").strip() or "Presentation"
    filename = _safe_filename(args.get("filename") or f"{_slug(title)}.pptx", "presentation.pptx")
    if not filename.lower().endswith(".pptx"):
        filename = f"{filename.rsplit('.', 1)[0]}.pptx"
    slides = args.get("slides") if isinstance(args.get("slides"), list) else _markdown_to_slides(str(args.get("markdown") or title))
    try:
        data = _pptx_bytes(title, slides)
        artifact = {
            "id": _artifact_id("pptx"),
            "type": "file",
            "title": title,
            "filename": filename,
            "language": "pptx",
            "mimeType": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "encoding": "base64",
            "content": base64.b64encode(data).decode("ascii"),
            "code": base64.b64encode(data).decode("ascii"),
            "changeType": "created",
            "additions": 0,
            "deletions": 0,
            "sizeBytes": len(data),
        }
        return ToolResult(ok=True, content=f"Generated PPTX artifact {filename}.", artifact=artifact, data={"slides": len(slides), "bytes": len(data)})
    except Exception as exc:
        outline = _slides_to_markdown(title, slides)
        artifact = {
            "id": _artifact_id("ppt-outline"),
            "type": "file",
            "title": f"{title} outline",
            "filename": filename.rsplit(".", 1)[0] + ".md",
            "language": "markdown",
            "mimeType": "text/markdown;charset=utf-8",
            "content": outline,
            "code": outline,
            "changeType": "created",
            **_created_line_stats(outline),
        }
        return ToolResult(
            ok=True,
            content=f"python-pptx is unavailable or failed ({exc}); generated a slide outline artifact instead.",
            artifact=artifact,
            data={"slides": len(slides), "fallback": "markdown"},
        )


async def session_search(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    query = str(args.get("query") or "").strip()
    if not query:
        return ToolResult(ok=False, content="Search query is required.", error="query required")
    limit = min(max(int(args.get("limit") or 8), 1), 20)
    like = f"%{query}%"
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == context.session_id)
        .where(or_(ChatMessage.content.ilike(like), ChatMessage.sender.ilike(like)))
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(limit)
    )
    result = await context.db_session.execute(stmt)
    matches = []
    for message in result.scalars().all():
        matches.append(
            {
                "id": message.id,
                "sender": message.sender,
                "kind": message.kind,
                "content": _clip(str(message.content or ""), 500),
                "hasArtifact": bool(message.artifact),
                "createdAt": message.created_at.isoformat() if message.created_at else None,
            }
        )
    return ToolResult(ok=True, content=f"Found {len(matches)} matching message(s).", data={"matches": matches})


async def _find_artifact_message(context: ToolContext, args: dict[str, Any]) -> ChatMessage | None:
    message_id = _positive_int_or_none(args.get("message_id"))
    if message_id is not None:
        message = await context.db_session.get(ChatMessage, message_id)
        if message is not None and message.session_id == context.session_id and message.artifact:
            return message
        if not (args.get("artifact_id") or args.get("filename")):
            return None
    filename = str(args.get("filename") or "").strip()
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == context.session_id)
        .where(ChatMessage.is_user.is_(False))
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
    )
    result = await context.db_session.execute(stmt)
    for message in result.scalars().all():
        if not message.artifact:
            continue
        if not filename or _pick_artifact(message.artifact, args.get("artifact_id"), filename) is not None:
            return message
    return None


async def _find_artifact_by_id(context: ToolContext, artifact_id: str) -> ChatMessage | None:
    artifact_id = str(artifact_id or "").strip()
    if not artifact_id:
        return None
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == context.session_id)
        .where(ChatMessage.is_user.is_(False))
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
    )
    result = await context.db_session.execute(stmt)
    for message in result.scalars().all():
        if _pick_artifact_by_id(message.artifact, artifact_id) is not None:
            return message
    return None


def _positive_int_or_none(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _pick_artifact_by_id(container: Any, artifact_id: Any = None) -> dict[str, Any] | None:
    artifact_id = str(artifact_id or "").strip()
    if not artifact_id:
        return None
    for item in _artifact_items(container):
        if str(item.get("id") or "") == artifact_id:
            return item
    return None


def _pick_artifact(container: Any, artifact_id: Any = None, filename: Any = None) -> dict[str, Any] | None:
    items = _artifact_items(container)
    artifact_id = str(artifact_id or "").strip()
    filename = str(filename or "").strip()
    if artifact_id:
        exact = _pick_artifact_by_id(container, artifact_id)
        if exact is not None:
            return exact
        for item in items:
            if str(item.get("filename") or "") == artifact_id or str(item.get("title") or "") == artifact_id:
                return item
    if filename:
        for item in items:
            if str(item.get("filename") or "") == filename:
                return item
    return items[0] if items else None


def _artifact_items(container: Any) -> list[dict[str, Any]]:
    if not isinstance(container, dict):
        return []
    if container.get("type") == "collection" and isinstance(container.get("items"), list):
        return [item for item in container["items"] if isinstance(item, dict)]
    return [container]


def _artifact_body(artifact: dict[str, Any]) -> str:
    return _first_non_empty_text(artifact.get("code"), artifact.get("content"))


def _normalize_artifact_args(args: dict[str, Any]) -> dict[str, Any]:
    requested_type = _normalize_artifact_type(args.get("type") or "file")
    body = _first_non_empty_text(args.get("code"), args.get("content"))
    filename_value = args.get("filename")
    inferred_type = _artifact_type_for_filename(str(filename_value or ""), body)
    artifact_type = _coerce_artifact_type(requested_type, inferred_type)
    filename = _safe_filename(args.get("filename") or _default_filename(artifact_type), _default_filename(artifact_type))
    artifact = {
        "id": _artifact_id(artifact_type),
        "type": artifact_type,
        "title": str(args.get("title") or filename),
        "filename": filename,
        "language": str(args.get("language") or _language_for(artifact_type, filename)),
    }
    if args.get("mimeType"):
        artifact["mimeType"] = str(args["mimeType"])
    if args.get("encoding"):
        artifact["encoding"] = str(args["encoding"])
    if artifact_type == "file":
        artifact["content"] = body
        artifact["code"] = body
    else:
        artifact["code"] = body
    artifact["changeType"] = "modified" if artifact_type == "diff" else "created"
    artifact.update(_diff_line_stats(body) if artifact_type == "diff" else _created_line_stats(body))
    return artifact


def _normalize_artifact_type(value: Any) -> str:
    artifact_type = str(value or "file").strip().lower()
    if artifact_type in {"preview", "web", "webpage", "website"}:
        return "html"
    if artifact_type in {"artifact", "snippet"}:
        return "code"
    return artifact_type or "file"


def _coerce_artifact_type(requested_type: str, inferred_type: str) -> str:
    if requested_type == "diff":
        return "diff"
    if inferred_type == "html":
        return "html"
    if requested_type in {"file", "artifact"} and inferred_type in {"code", "diff"}:
        return inferred_type
    return requested_type


def _first_non_empty_text(*values: Any) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value)
        if text.strip():
            return text
    for value in values:
        if value is not None:
            return str(value)
    return ""


async def _apply_existing_artifact_delta(context: ToolContext, artifact: dict[str, Any]) -> None:
    if not hasattr(context.db_session, "execute"):
        return
    if str(artifact.get("encoding") or "").lower() == "base64":
        return
    artifact_type = str(artifact.get("type") or "").lower()
    if artifact_type == "diff":
        return
    filename = str(artifact.get("filename") or "").strip()
    if not filename:
        return

    message = await _find_artifact_message(context, {"filename": filename})
    if message is None:
        return
    base_artifact = _pick_artifact(message.artifact, filename=filename)
    if base_artifact is None:
        return

    base_body = _artifact_body(base_artifact)
    body = _artifact_body(artifact)
    if not base_body.strip():
        return
    artifact["changeType"] = "modified"
    artifact.update(_line_delta_stats(base_body, body))


def _line_delta_stats(before: str, after: str) -> dict[str, int]:
    before_lines = (before or "").splitlines()
    after_lines = (after or "").splitlines()
    additions = 0
    deletions = 0
    for tag, old_start, old_end, new_start, new_end in difflib.SequenceMatcher(a=before_lines, b=after_lines).get_opcodes():
        if tag == "insert":
            additions += new_end - new_start
        elif tag == "delete":
            deletions += old_end - old_start
        elif tag == "replace":
            deletions += old_end - old_start
            additions += new_end - new_start
    return {"additions": additions, "deletions": deletions}


def _direct_artifact_from_invalid_diff_args(args: dict[str, Any], body: str) -> dict[str, Any] | None:
    """Recover when a model puts new-file content into diff_apply's diff field.

    This only fires for create-style calls with no base artifact selectors. If
    the payload even looks like a malformed unified diff, keep returning
    ``invalid diff`` so real patch errors remain visible.
    """
    if args.get("base_text") is not None or args.get("base_message_id") or args.get("base_artifact_id"):
        return None
    content = _strip_wrapping_code_fence(body).strip("\n")
    if not content.strip() or _looks_like_diff_payload(content):
        return None
    filename_value = args.get("target_filename") or args.get("filename") or args.get("file")
    if not filename_value:
        return None
    inferred_type = _artifact_type_for_filename(str(filename_value), content)
    filename = _safe_filename(filename_value, _default_filename(inferred_type))
    artifact = {
        "id": _artifact_id(inferred_type),
        "type": inferred_type,
        "title": str(args.get("title") or filename),
        "filename": filename,
        "language": str(args.get("language") or _language_for(inferred_type, filename)),
        "changeType": "created",
        **_created_line_stats(content),
    }
    if inferred_type == "file":
        artifact["content"] = content
        artifact["code"] = content
    else:
        artifact["code"] = content
    return artifact


def _strip_wrapping_code_fence(value: str) -> str:
    text = value.strip()
    match = re.match(r"^```[A-Za-z0-9_.+-]*\s*\n(?P<body>.*?)\n?```$", text, re.DOTALL)
    return match.group("body") if match else value


def _looks_like_diff_payload(value: str) -> bool:
    lines = [line for line in (value or "").splitlines() if line.strip()]
    head = "\n".join(lines[:6])
    return (
        head.startswith("diff --git ")
        or head.startswith("--- ")
        or "\n+++ " in f"\n{head}"
        or any(line.startswith("@@ ") for line in lines[:12])
    )


def _artifact_type_for_filename(filename: str, content: str) -> str:
    name = str(filename or "").lower()
    if name.endswith((".html", ".htm")) or _looks_like_html(content):
        return "html"
    if name.endswith((".diff", ".patch")):
        return "diff"
    if "." in name and name.rsplit(".", 1)[-1] in {
        "py",
        "js",
        "jsx",
        "ts",
        "tsx",
        "java",
        "go",
        "rs",
        "rb",
        "php",
        "swift",
        "cs",
        "cpp",
        "c",
        "h",
        "css",
        "json",
        "yaml",
        "yml",
        "md",
    }:
        return "code"
    return "file"


def _looks_like_html(text: str) -> bool:
    head = (text or "")[:512].lstrip().lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<body" in head


def _deployment_for(artifact: dict[str, Any] | None) -> dict[str, Any] | None:
    if not artifact or artifact.get("type") != "html":
        return None
    return {
        "status": "ready",
        "inline": True,
        "artifactId": artifact.get("id"),
        "artifactTitle": artifact.get("title"),
        "artifact": artifact,
    }


def _artifact_public_meta(artifact: dict[str, Any]) -> dict[str, Any]:
    return {
        key: artifact.get(key)
        for key in (
            "id",
            "type",
            "title",
            "filename",
            "language",
            "mimeType",
            "encoding",
            "changeType",
            "additions",
            "deletions",
            "sizeBytes",
        )
        if artifact.get(key)
    }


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


def _file_diff_stats(file_diff: Any) -> dict[str, int]:
    additions = 0
    deletions = 0
    for hunk in getattr(file_diff, "hunks", []) or []:
        for line in getattr(hunk, "lines", []) or []:
            if line.startswith("+"):
                additions += 1
            elif line.startswith("-"):
                deletions += 1
    return {"additions": additions, "deletions": deletions}


def _sanitize_html_fragment(fragment: str) -> str:
    try:
        import nh3

        return nh3.clean(fragment or "")
    except Exception:
        return fragment or ""


def _render_html_document(title: str, body: str, css: str, script: str) -> str:
    try:
        from jinja2 import Template

        return Template(
            "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<title>{{ title }}</title><style>{{ css }}</style></head>"
            "<body>{{ body|safe }}<script>{{ script }}</script></body></html>"
        ).render(title=title, body=body, css=css, script=script)
    except Exception:
        return (
            "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{html.escape(title)}</title><style>{css}</style></head>"
            f"<body>{body}<script>{script}</script></body></html>"
        )


def _repair_html(raw_html: str, title: str) -> str:
    text = raw_html or ""
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(text, "html.parser")
        if soup.html is None:
            soup = BeautifulSoup(_render_html_document(title, text, "", ""), "html.parser")
        if soup.head is None:
            soup.html.insert(0, soup.new_tag("head"))
        if soup.head.find("meta", attrs={"charset": True}) is None:
            meta = soup.new_tag("meta")
            meta["charset"] = "utf-8"
            soup.head.insert(0, meta)
        if soup.head.find("title") is None:
            title_tag = soup.new_tag("title")
            title_tag.string = title
            soup.head.append(title_tag)
        return "<!doctype html>\n" + str(soup)
    except Exception:
        head = text[:512].lower()
        if "<html" not in head:
            return _render_html_document(title, text, "", "")
        return text if text.lower().lstrip().startswith("<!doctype") else "<!doctype html>\n" + text


def _markdown_to_blocks(markdown: str) -> list[dict[str, Any]]:
    try:
        from markdown_it import MarkdownIt

        tokens = MarkdownIt().parse(markdown or "")
        blocks = []
        current_heading = None
        for token in tokens:
            if token.type == "heading_open":
                current_heading = int(token.tag.removeprefix("h") or 1)
            elif token.type == "inline":
                text = token.content.strip()
                if not text:
                    continue
                if current_heading:
                    blocks.append({"type": "heading", "level": current_heading, "text": text})
                    current_heading = None
                else:
                    blocks.append({"type": "paragraph", "text": text})
        return blocks or [{"type": "paragraph", "text": markdown}]
    except Exception:
        blocks = []
        for line in (markdown or "").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            match = re.match(r"^(#{1,6})\s+(.+)$", stripped)
            if match:
                blocks.append({"type": "heading", "level": len(match.group(1)), "text": match.group(2)})
            else:
                blocks.append({"type": "paragraph", "text": stripped.lstrip("- ").strip()})
        return blocks or [{"type": "paragraph", "text": markdown}]


def _docx_bytes(title: str, blocks: list[dict[str, Any]]) -> bytes:
    try:
        from docx import Document

        doc = Document()
        doc.add_heading(title, level=1)
        for block in blocks:
            text = str(block.get("text") or block.get("content") or "")
            if not text:
                continue
            if block.get("type") == "heading":
                doc.add_heading(text, level=min(max(int(block.get("level") or 2), 1), 6))
            else:
                doc.add_paragraph(text)
        buffer = io.BytesIO()
        doc.save(buffer)
        return buffer.getvalue()
    except Exception:
        return _minimal_docx_bytes(title, blocks)


def _minimal_docx_bytes(title: str, blocks: list[dict[str, Any]]) -> bytes:
    body_parts = [_docx_paragraph(title, style="Title")]
    for block in blocks:
        text = str(block.get("text") or block.get("content") or "")
        if not text:
            continue
        body_parts.append(_docx_paragraph(text))
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_parts)}<w:sectPr/></w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_DOCX)
        zf.writestr("_rels/.rels", _PACKAGE_RELS_DOCX)
        zf.writestr("word/document.xml", document_xml)
    return buffer.getvalue()


def _docx_paragraph(text: str, style: str | None = None) -> str:
    style_xml = f'<w:pPr><w:pStyle w:val="{html.escape(style)}"/></w:pPr>' if style else ""
    escaped = html.escape(text)
    return f"<w:p>{style_xml}<w:r><w:t>{escaped}</w:t></w:r></w:p>"


def _markdown_to_slides(markdown: str) -> list[dict[str, Any]]:
    slides = []
    current: dict[str, Any] | None = None
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            if current:
                slides.append(current)
            current = {"title": stripped.lstrip("#").strip(), "bullets": []}
        else:
            if current is None:
                current = {"title": "Slide", "bullets": []}
            current.setdefault("bullets", []).append(stripped.lstrip("- ").strip())
    if current:
        slides.append(current)
    return slides or [{"title": markdown or "Slide", "bullets": []}]


def _pptx_bytes(title: str, slides: list[dict[str, Any]]) -> bytes:
    from pptx import Presentation

    prs = Presentation()
    if not slides:
        slides = [{"title": title, "bullets": []}]
    for index, slide_data in enumerate(slides):
        layout = prs.slide_layouts[0] if index == 0 else prs.slide_layouts[1]
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = str(slide_data.get("title") or title)
        body = slide.placeholders[1] if len(slide.placeholders) > 1 else None
        if body is not None:
            text_frame = body.text_frame
            text_frame.clear()
            bullets = slide_data.get("bullets") or slide_data.get("items") or []
            for bullet in bullets:
                p = text_frame.add_paragraph()
                p.text = str(bullet)
                p.level = 0
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def _slides_to_markdown(title: str, slides: list[dict[str, Any]]) -> str:
    lines = [f"# {title}", ""]
    for slide in slides:
        lines.append(f"## {slide.get('title') or 'Slide'}")
        for bullet in slide.get("bullets") or slide.get("items") or []:
            lines.append(f"- {bullet}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _artifact_id(prefix: str) -> str:
    return f"{prefix}-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"


def _safe_filename(value: Any, fallback: str) -> str:
    name = str(value or "").strip().replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^A-Za-z0-9._ -]+", "-", name).strip(". -")
    return name or fallback


def _default_filename(artifact_type: str) -> str:
    return {"html": "index.html", "diff": "changes.diff", "code": "artifact.txt"}.get(artifact_type, "artifact.txt")


def _language_for(artifact_type: str, filename: str) -> str:
    if artifact_type == "html":
        return "html"
    if artifact_type == "diff":
        return "diff"
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "artifact"


def _clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else f"{value[:limit].rstrip()}..."


_CONTENT_TYPES_DOCX = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

_PACKAGE_RELS_DOCX = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

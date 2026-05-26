"""Multimodal content assembly for vision-capable LLMs.

Translates AgentHub attachment descriptors (image / file / text) into the
provider-specific content-block shapes the OpenAI and Anthropic SDKs accept.

For non-vision providers (CLI tools, plain text models), callers should fall
back to ``summarize_attachments_as_text`` so the agent at least knows what was
attached.
"""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

from ..database import BASE_DIR

UPLOAD_DIR = BASE_DIR / "uploads"

# Inline small text files into the prompt so non-vision models can still react.
TEXT_INLINE_LIMIT = 64 * 1024  # 64 KiB

# Per-message safety cap to avoid blowing up the request body.
MAX_IMAGES_PER_MESSAGE = 6


def _resolve_upload_path(upload_id: str) -> Path | None:
    if not upload_id:
        return None
    matches = list(UPLOAD_DIR.glob(f"{upload_id}__*"))
    return matches[0] if matches else None


def _read_attachment(attachment: dict[str, Any]) -> tuple[bytes, str] | None:
    path = _resolve_upload_path(str(attachment.get("id", "")))
    if path is None or not path.is_file():
        return None
    mime = attachment.get("mime") or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    try:
        return path.read_bytes(), mime
    except OSError:
        return None


def is_image(attachment: dict[str, Any]) -> bool:
    if attachment.get("kind") == "image":
        return True
    return str(attachment.get("mime") or "").startswith("image/")


def is_text(attachment: dict[str, Any]) -> bool:
    if is_image(attachment):
        return False
    mime = str(attachment.get("mime") or "")
    if mime.startswith("text/"):
        return True
    # Common code/text-ish mimes that don't start with text/
    return mime in {
        "application/json",
        "application/javascript",
        "application/xml",
        "application/x-yaml",
        "application/x-sh",
    }


def image_data_url(attachment: dict[str, Any]) -> str | None:
    payload = _read_attachment(attachment)
    if payload is None:
        return None
    data, mime = payload
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def text_inline(attachment: dict[str, Any]) -> str | None:
    payload = _read_attachment(attachment)
    if payload is None:
        return None
    data, _ = payload
    if len(data) > TEXT_INLINE_LIMIT:
        data = data[:TEXT_INLINE_LIMIT]
        truncated = True
    else:
        truncated = False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = data.decode("utf-8", errors="replace")
        except Exception:
            return None
    if truncated:
        text += f"\n\n... (truncated at {TEXT_INLINE_LIMIT} bytes)"
    return text


def summarize_attachments_as_text(attachments: list[dict[str, Any]]) -> str:
    """Compact human-readable list for adapters that can't ingest binary data."""
    if not attachments:
        return ""
    lines = ["[用户附件]"]
    for index, item in enumerate(attachments, start=1):
        kind = item.get("kind") or "file"
        name = item.get("filename") or item.get("id") or "attachment"
        mime = item.get("mime") or ""
        size = int(item.get("size") or 0)
        size_str = f"{max(1, size // 1024)}KB" if size else "?"
        lines.append(f"{index}. [{kind}] {name} ({mime}, {size_str})")
    return "\n".join(lines)


def build_openai_user_content(text: str, attachments: list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    """Build OpenAI-compatible chat ``content`` for a user turn.

    Returns a plain string when there's nothing visual or no attachments at
    all. Otherwise returns the multimodal block list. Text files are inlined
    into the textual block so non-vision models still get value.
    """
    attachments = attachments or []
    images = [a for a in attachments if is_image(a)][:MAX_IMAGES_PER_MESSAGE]
    text_files = [a for a in attachments if is_text(a)]
    other_files = [a for a in attachments if not is_image(a) and not is_text(a)]

    body = (text or "").strip()

    for tf in text_files:
        content = text_inline(tf)
        if content is None:
            continue
        body = (body + f"\n\n[文件: {tf.get('filename', 'file')}]\n```\n{content}\n```").strip()

    if other_files:
        names = ", ".join(a.get("filename", "?") for a in other_files)
        body = (body + f"\n\n[其他附件] {names}").strip()

    if not images:
        return body or text or ""

    blocks: list[dict[str, Any]] = []
    if body:
        blocks.append({"type": "text", "text": body})
    for img in images:
        url = image_data_url(img)
        if url:
            blocks.append({"type": "image_url", "image_url": {"url": url}})
    return blocks if blocks else (body or text or "")


def build_anthropic_user_content(text: str, attachments: list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    """Build Anthropic Messages API ``content`` for a user turn."""
    attachments = attachments or []
    images = [a for a in attachments if is_image(a)][:MAX_IMAGES_PER_MESSAGE]
    text_files = [a for a in attachments if is_text(a)]
    other_files = [a for a in attachments if not is_image(a) and not is_text(a)]

    body = (text or "").strip()

    for tf in text_files:
        content = text_inline(tf)
        if content is None:
            continue
        body = (body + f"\n\n[文件: {tf.get('filename', 'file')}]\n```\n{content}\n```").strip()

    if other_files:
        names = ", ".join(a.get("filename", "?") for a in other_files)
        body = (body + f"\n\n[其他附件] {names}").strip()

    if not images:
        return body or text or ""

    blocks: list[dict[str, Any]] = []
    for img in images:
        payload = _read_attachment(img)
        if payload is None:
            continue
        data, mime = payload
        blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": mime,
                    "data": base64.b64encode(data).decode("ascii"),
                },
            }
        )
    if body:
        blocks.append({"type": "text", "text": body})
    return blocks if blocks else (body or text or "")

"""File and image upload endpoints.

Stores each upload on disk under ``backend/uploads/`` keyed by a UUID-based id
that doubles as the URL slug. The frontend POSTs a multipart form, gets back
an attachment descriptor, and includes it in the next chat message.

Files are served back by ``GET /uploads/{id}`` (route order matters: see
``main.py``). Public-by-id model — anyone with the id can fetch — which is
fine for a single-tenant dev tool but should be revisited if the platform
gains real auth.
"""

from __future__ import annotations

import mimetypes
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from ..database import BASE_DIR

router = APIRouter()

UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

MAX_BYTES = 25 * 1024 * 1024  # 25 MiB per file
ALLOWED_PREFIXES = ("image/", "video/", "audio/", "text/", "application/")

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\-]+")


def _sanitize(name: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", name.strip() or "file")
    return cleaned[:120] or "file"


def _kind(mime: str) -> str:
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    return "file"


def _descriptor(upload_id: str, filename: str, mime: str, size: int) -> dict[str, Any]:
    return {
        "id": upload_id,
        "filename": filename,
        "mime": mime,
        "size": size,
        "kind": _kind(mime),
        "url": f"/api/uploads/{upload_id}",
        "createdAt": datetime.utcnow().isoformat(),
    }


@router.post("/uploads", status_code=status.HTTP_201_CREATED)
async def upload_file(file: UploadFile = File(...)) -> dict[str, Any]:
    original_name = _sanitize(file.filename or "file")
    mime = file.content_type or mimetypes.guess_type(original_name)[0] or "application/octet-stream"

    if not any(mime.startswith(prefix) for prefix in ALLOWED_PREFIXES):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=f"Unsupported mime type: {mime}")

    upload_id = uuid.uuid4().hex
    target = UPLOAD_DIR / f"{upload_id}__{original_name}"
    written = 0

    try:
        with target.open("wb") as fp:
            while True:
                chunk = await file.read(1024 * 64)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"File exceeds {MAX_BYTES // (1024 * 1024)} MiB limit",
                    )
                fp.write(chunk)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    return _descriptor(upload_id, original_name, mime, written)


@router.get("/uploads/{upload_id}")
async def fetch_upload(upload_id: str):
    if not _SAFE_NAME_RE.sub("", upload_id).isalnum():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid upload id")

    matches = list(UPLOAD_DIR.glob(f"{upload_id}__*"))
    if not matches:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found")

    path = matches[0]
    filename = path.name.split("__", 1)[1] if "__" in path.name else path.name
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return FileResponse(path, media_type=mime, filename=filename)

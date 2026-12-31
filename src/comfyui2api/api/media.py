"""Private browser caching for already authorized local media."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Annotated, Literal

from fastapi import HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from PIL import Image

from comfyui2api.media.thumbnails import chat_preview

ChatPreview = Annotated[Literal["attachment", "result"] | None, Query(include_in_schema=False)]


def _headers(etag: str, policy: str) -> dict[str, str]:
    return {
        "Cache-Control": f"private, {policy}",
        "Vary": "Cookie, Authorization",
        "X-Content-Type-Options": "nosniff",
        "ETag": etag,
    }


def _unchanged(request: Request, etag: str) -> bool:
    tags = request.headers.get("if-none-match", "").split(",")
    return any(tag.strip().removeprefix("W/") in {etag, "*"} for tag in tags)


def media_file(request: Request, path: Path, media_type: str | None = None) -> Response:
    # Recheck access and the current file before reusing full-resolution bytes.
    response = FileResponse(path, media_type=media_type, stat_result=path.stat())
    etag = response.headers["etag"]
    headers = _headers(etag, "no-cache")
    if _unchanged(request, etag):
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return response


async def preview_response(request: Request, path: Path, variant: str, *, video: bool = False) -> Response:
    stat = path.stat()
    etag = f'"chat-v1-{variant}-{stat.st_mtime_ns:x}-{stat.st_size:x}"'
    headers = _headers(etag, "max-age=300")
    if _unchanged(request, etag):
        return Response(status_code=304, headers=headers)
    try:
        async with request.app.state.thumbnail_slots:
            data = await asyncio.to_thread(chat_preview, path, variant, video)
    except (OSError, ValueError, subprocess.SubprocessError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, detail="无法读取图片预览") from exc
    return Response(data, media_type="image/jpeg" if video else "image/webp", headers=headers)

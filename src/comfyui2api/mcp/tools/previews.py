from __future__ import annotations

import asyncio
import base64
import subprocess
from pathlib import Path
from typing import Any

from fastapi import Request
from PIL import Image

from comfyui2api.media.thumbnails import output_thumbnail
from comfyui2api.services.task_queries import task_view

MAX_INLINE_FULL_IMAGE_BYTES = 10 * 1024 * 1024


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _output_file_path(
    request: Request, row: dict[str, Any], output_id: str
) -> tuple[Path, dict[str, Any]] | None:
    settings = request.app.state.settings
    task_id = row["id"]
    asset = next(
        (
            a
            for a in (row.get("output") or {}).get("assets", [])
            if a.get("id") == output_id
        ),
        None,
    )
    if asset and asset.get("path"):
        folder = settings.task_dir(task_id)
        path = (folder / str(asset["path"])).resolve()
        if _inside(path, folder) and path.is_file():
            return path, asset
    return _legacy_video(settings, task_id, row, output_id)


def _legacy_video(settings, task_id, row, output_id):
    if row.get("video_path") and output_id == "output-1":
        path = Path(str(row["video_path"]))
        if not path.is_absolute():
            path = settings.data_dir / path
        path = path.resolve()
        if _inside(path, settings.data_dir) and path.is_file():
            return path, {
                "id": "output-1",
                "type": "video",
                "mime_type": "video/mp4",
                "filename": f"{task_id}.mp4",
            }
    return None


async def _append_preview(
    request: Request, row: dict, mode: str, out: dict, blocks: list, warnings: list
) -> None:
    resolved = _output_file_path(request, row, str(out["id"]))
    if resolved is None:
        return
    path, asset = resolved
    kind = str(asset.get("type") or out.get("type") or "")
    if kind not in {"image", "video"}:
        return
    if mode == "full" and kind == "image":
        if await _full_preview(path, asset, out, blocks, warnings):
            return
    try:
        async with request.app.state.thumbnail_slots:
            thumb = await asyncio.to_thread(output_thumbnail, path, kind)
        blocks.append(
            {
                "type": "image",
                "data": base64.b64encode(thumb).decode("ascii"),
                "mimeType": "image/jpeg",
            }
        )
    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
        Image.DecompressionBombError,
    ):
        warnings.append(f"{out['id']} 无法生成缩略图预览")


async def _collect_previews(
    request: Request,
    row: dict[str, Any],
    mode: str,
) -> tuple[list[dict[str, str]], list[str]]:
    """Build optional MCP ImageContent blocks for completed image/video outputs."""
    if mode == "none" or row.get("status") != "completed":
        return [], []
    if mode not in {"thumbnail", "full"}:
        raise ValueError("include_preview 仅支持 none、thumbnail 或 full")

    view = task_view(row)
    outputs = view.get("outputs") or []
    primaries = [o for o in outputs if o.get("role") == "primary"] or outputs
    blocks: list[dict[str, str]] = []
    warnings: list[str] = []

    for out in primaries:
        await _append_preview(request, row, mode, out, blocks, warnings)

    return blocks, warnings


async def _full_preview(path, asset, out, blocks, warnings):
    try:
        size = path.stat().st_size
        if size <= MAX_INLINE_FULL_IMAGE_BYTES:
            raw = await asyncio.to_thread(path.read_bytes)
            blocks.append(
                {
                    "type": "image",
                    "data": base64.b64encode(raw).decode("ascii"),
                    "mimeType": str(
                        asset.get("mime_type") or out.get("mime_type") or "image/png"
                    ),
                }
            )
            return True
        warnings.append(f"{out['id']} 体积超过 10 MiB，已自动降级为缩略图预览")
    except OSError:
        warnings.append(f"{out['id']} 原图读取失败")
        return True
    return False

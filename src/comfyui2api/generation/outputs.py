"""Persist primary assets atomically and publish their task-relative metadata."""
from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from comfyui2api.clients.comfyui import ComfyOutput, ComfyUIError
from comfyui2api.core.clock import utc_now
from comfyui2api.generation import task_audit
from comfyui2api.generation.run import TaskRun
from comfyui2api.media.images import prepare_image_output

VideoProbe = Callable[[Path], Awaitable[dict | None]]


def write_output(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(data)
    temp.replace(path)


def _apply_video_info(asset: dict, probed: dict) -> None:
    for field in ("width", "height"):
        value = probed.get(field)
        if isinstance(value, int) and value > 0:
            asset[field] = value
    duration = probed.get("duration")
    if isinstance(duration, (int, float)) and duration > 0:
        asset["duration"] = round(float(duration), 3)


def _metadata(run: TaskRun, path: Path, kind: str, seed: int, mime: str) -> dict:
    return {
        "id": path.stem, "type": kind, "role": "primary", "seed": seed,
        "width": run.request["width"], "height": run.request["height"],
        "path": path.relative_to(run.folder).as_posix(),
        "url": f"/v1/tasks/{run.task_id}/outputs/{path.stem}",
        "mime_type": mime, "filename": f"{run.task_id}-{path.name}", "size_bytes": path.stat().st_size,
    }


async def save_asset(
    run: TaskRun, outputs: list[ComfyOutput], kind: str, index: int, probe: VideoProbe,
) -> dict:
    if not outputs:
        raise ComfyUIError("指定节点未返回产物", "COMFYUI_NO_OUTPUT")
    if kind == "image" and len(outputs) != 1:
        raise ComfyUIError("工作流每次应返回一张主图片；请将批次绑定到 n", "OUTPUT_COUNT_MISMATCH")

    run.update(stage="saving_outputs")
    request = run.request
    output = outputs[0]
    if kind == "image":
        return image_asset(run, output.data, index)
    data = output.data
    ext, mime = Path(output.filename).suffix or ".mp4", output.mime_type
    path = run.folder / "outputs" / f"output-{index + 1}{ext}"
    write_output(path, data)
    asset = _metadata(run, path, kind, (request["seed"] + index) % (2**53), mime)
    if kind == "video":
        asset["duration"] = request["seconds"]
        probed = await probe(path)
        if isinstance(probed, dict):
            _apply_video_info(asset, probed)
        elif request.get("input_video_duration"):
            asset["duration"] = request["input_video_duration"]
    return asset


def image_asset(run: TaskRun, data: bytes, index: int) -> dict:
    fmt = run.request.get("output_format", "png")
    data = prepare_image_output(data, fmt, (run.request["width"], run.request["height"]))
    path = run.folder / "outputs" / f"output-{index + 1}.{fmt}"
    write_output(path, data)
    return _metadata(run, path, "image", (run.request["seed"] + index) % (2**53), "image/" + fmt)


async def merged_asset(run: TaskRun, path: Path, probe: VideoProbe) -> dict:
    asset = _metadata(run, path, "video", run.request["seed"], "video/mp4")
    asset["duration"] = run.request.get("input_video_duration") or run.request["seconds"]
    probed = await probe(path)
    if isinstance(probed, dict):
        _apply_video_info(asset, probed)
    return asset


def publish(run: TaskRun, assets: list[dict], total: int, pid: str | None) -> bool:
    """Commit the asset list and next resume point in the same SQLite update."""
    finished = len(assets) == total
    fields: dict[str, Any] = {
        "output_json": json.dumps({"assets": assets}, ensure_ascii=False),
        "comfy_prompt_id": pid if finished else None,
    }
    if run.request.get("backend_kind") == "tela":
        fields["submission_state"] = "published" if finished else None
    if assets[0]["type"] == "video":
        fields["video_path"] = (Path("tasks") / run.task_id / assets[0]["path"]).as_posix()
    if finished:
        fields.update(status="completed", stage="finished", progress=100, completed_at=utc_now())
    else:
        fields.update(progress=int(len(assets) / total * 100))
    saved = run.update(**fields)
    if saved:
        task_audit.status(run.admin, saved)
    return saved is not None

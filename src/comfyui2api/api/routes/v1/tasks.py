"""The production v1 contract shared by image and video clients."""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from PIL import Image

from comfyui2api.api.deps import authenticate, fail, get_row, public_router
from comfyui2api.api.media import ChatPreview, media_file, preview_response
from comfyui2api.generation.manager import (
    TERMINAL_STATUSES,
    TaskStateError,
)
from comfyui2api.media.thumbnails import output_thumbnail
from comfyui2api.schemas.common import ErrorResponse
from comfyui2api.schemas.tasks import (
    CancelRequest,
    RetryRequest,
    Task,
    TaskDetails,
    TaskList,
)
from comfyui2api.services.task_queries import input_assets, task_details, task_view

router = public_router()

@router.get("/v1/tasks", tags=["任务管理"], response_model=TaskList, summary="查询任务队列与历史")
async def list_tasks(request: Request, limit: int = Query(50, ge=1, le=100), cursor: str | None = None, type: Literal["image", "video"] | None = None, status: Literal["queued", "running", "cancelling", "completed", "failed", "cancelled"] | None = None, model: str | None = None, session_id: str | None = None, client_id: str | None = None):
    authenticate(request)
    filters = [type, status, model, session_id, client_id]
    before = None
    if cursor:
        try:
            saved = json.loads(base64.urlsafe_b64decode(cursor))
            if saved["filters"] != filters:
                raise ValueError()
            before = tuple(saved["before"])
        except Exception:
            fail(422, "INVALID_CURSOR", "游标无效或筛选条件发生变化")
    rows = request.app.state.manager.store.list_tasks(limit=limit + 1, before=before, media_type=type, status=status, model=model, session_id=session_id, client_id=client_id)
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = base64.urlsafe_b64encode(json.dumps({"before": [rows[-1]["created_at"], rows[-1]["id"]], "filters": filters}).encode()).decode() if more else None
    return {"object": "list", "data": [task_view(r) for r in rows], "next_cursor": next_cursor, "has_more": more}

@router.get("/v1/tasks/{task_id}", tags=["任务管理"], response_model=Task, summary="查看任务状态")
async def get_task(request: Request, task_id: str):
    return task_view(get_row(request, task_id))

@router.post("/v1/tasks/{task_id}/cancel", tags=["任务管理"], response_model=Task, summary="明确取消指定任务")
async def cancel_task(request: Request, task_id: str, body: CancelRequest | None = None):
    get_row(request, task_id)
    row = await request.app.state.manager.cancel(task_id, (body.reason if body else None) or "api_request")
    return task_view(row)


@router.post(
    "/v1/tasks/{task_id}/retry",
    tags=["任务管理"],
    response_model=Task,
    status_code=202,
    summary="从失败断点重试任务",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
async def retry_task(request: Request, response: Response, task_id: str, body: RetryRequest | None = None):
    get_row(request, task_id)
    try:
        row = await request.app.state.manager.retry(
            task_id,
            refresh_media_understanding=bool(body.refresh_media_understanding) if body else False,
        )
    except TaskStateError as exc:
        fail(409, exc.code, str(exc))
    if row is None:
        fail(404, "TASK_NOT_FOUND", "任务不存在或已删除")
    response.headers["Location"] = f"/v1/tasks/{task_id}"
    response.headers["Retry-After"] = "2"
    return task_view(row)


@router.get("/v1/tasks/{task_id}/details", tags=["任务管理"], response_model=TaskDetails, summary="查看原始输入、IR 与工作流执行过程")
async def get_details(request: Request, task_id: str):
    row = get_row(request, task_id)
    state = request.app.state
    return task_details(row, state.settings, state.manager.store.events(task_id), str(request.base_url))


@router.get("/v1/tasks/{task_id}/inputs/{input_id}", tags=["任务管理"], response_class=FileResponse, summary="读取任务素材")
async def get_input(request: Request, task_id: str, input_id: str, preview: ChatPreview = None):
    row = get_row(request, task_id)
    asset = next((a for a in input_assets(row) if a["id"] == input_id), None)
    if not asset:
        fail(404, "INPUT_NOT_FOUND", "任务素材不存在或尚未准备完毕")
    from comfyui2api.core.paths import task_input_path
    entry = row["request"][asset["type"] + "s"][asset["reference_index"] - 1]
    path = task_input_path(request.app.state.settings.task_dir(task_id), entry)
    if preview and asset["type"] in {"image", "video"}:
        return await preview_response(request, path, preview, video=asset["type"] == "video")
    return media_file(request, path, asset["mime_type"])

@router.get("/v1/tasks/{task_id}/outputs/{output_id}", tags=["任务管理"], response_class=FileResponse, summary="预览或下载产物")
async def get_output(request: Request, task_id: str, output_id: str, download: bool = False, preview: ChatPreview = None,
                     thumbnail: bool = Query(False, description="以正方形 JPEG 预览图片或视频首帧；下载时仍返回原文件。")):
    row = get_row(request, task_id)
    asset, path = _output_location(row, task_id, output_id, request.app.state.settings)
    if thumbnail and not download:
        if asset["type"] not in {"image", "video"}:
            fail(415, "THUMBNAIL_UNSUPPORTED", "此产物没有图像预览")
        try:
            async with request.app.state.thumbnail_slots:
                frame = await asyncio.to_thread(output_thumbnail, path, asset["type"])
        except (OSError, ValueError, subprocess.SubprocessError, Image.DecompressionBombError) as exc:
            raise HTTPException(422, detail={"code": "THUMBNAIL_UNAVAILABLE", "message": "无法读取产物缩略图"}) from exc
        return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})
    if download:
        return FileResponse(path, media_type=asset["mime_type"], filename=asset["filename"])
    if preview and asset["type"] in {"image", "video"}:
        return await preview_response(request, path, preview, video=asset["type"] == "video")
    return media_file(request, path, asset["mime_type"])

@router.delete("/v1/tasks/{task_id}", tags=["任务管理"], status_code=204, summary="删除已结束任务历史")
async def delete_task(request: Request, task_id: str):
    row = get_row(request, task_id)
    if row["status"] not in TERMINAL_STATUSES:
        fail(409, "TASK_NOT_TERMINAL", "运行中的任务不能删除，请明确取消后等待结束")
    request.app.state.manager.store.update(task_id, deleted=1)
    # Retain media while other task/session references may exist; tombstone prevents replay.
    return Response(status_code=204)


def _output_location(row, task_id, output_id, settings):
    asset = next((a for a in (row.get("output") or {}).get("assets", []) if a["id"] == output_id), None)
    if asset:
        path = settings.task_dir(task_id) / asset["path"]
    elif row.get("video_path") and output_id == "output-1":
        path = Path(row["video_path"])
        if not path.is_absolute():
            path = settings.data_dir / path
        asset = {"type": "video", "mime_type": "video/mp4", "filename": task_id + ".mp4"}
    else:
        fail(404, "OUTPUT_NOT_FOUND", "产物不存在或尚未完成")
    if not path.is_file():
        fail(404, "OUTPUT_NOT_FOUND", "产物文件不存在")
    return asset, path

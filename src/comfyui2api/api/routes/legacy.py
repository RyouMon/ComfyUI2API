"""Undocumented compatibility endpoints for existing video clients."""
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from comfyui2api.api.deps import get_row
from comfyui2api.generation.task_views import task_payload

router = APIRouter(prefix="/v1/videos", include_in_schema=False)


@router.get("/{task_id}")
async def get_video(request: Request, task_id: str) -> dict[str, Any]:
    return task_payload(get_row(request, task_id, video_only=True))


@router.get("/{task_id}/content")
async def video_content(request: Request, task_id: str) -> FileResponse:
    row = get_row(request, task_id, video_only=True)
    if row["status"] != "completed" or not row.get("video_path"):
        raise HTTPException(409, detail="视频尚未完成")
    settings = request.app.state.settings
    path = (settings.data_dir / row["video_path"]).resolve()
    roots = [(settings.data_dir / "videos").resolve(), settings.task_dir(task_id).resolve()]
    if not any(path.is_relative_to(root) for root in roots):
        raise HTTPException(500, detail="视频输出路径无效")
    if not path.is_file():
        raise HTTPException(404, detail="视频文件不存在")
    videos = (row.get("output") or {}).get("videos") or [{}]
    return FileResponse(
        path,
        media_type=videos[0].get("mime_type", "video/mp4"),
        filename=f"{task_id}.mp4",
    )


@router.post("/{task_id}/cancel")
async def cancel_video(request: Request, task_id: str) -> dict[str, Any]:
    get_row(request, task_id, video_only=True)
    row = await request.app.state.manager.cancel(task_id, "api_request")
    if row is None or row.get("deleted"):
        raise HTTPException(404, detail="视频任务不存在")
    return task_payload(row)

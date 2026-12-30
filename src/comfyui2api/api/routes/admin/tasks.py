from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from comfyui2api.api.routes.admin.request_logs import admin_request
from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.core.audit import safe_json


async def task_detail(request: Request, task_id: str) -> dict[str, Any]:
    _check_auth(request, request.app.state.settings)
    task = request.app.state.manager.get(task_id)
    log_id = (task or {}).get("request", {}).get("request_log_id")
    if not log_id:
        raise HTTPException(status_code=404, detail="任务尚无请求日志")
    return await admin_request(request, log_id)


async def understanding_report(request: Request, task_id: str) -> dict[str, Any]:
    settings = request.app.state.settings
    _check_auth(request, settings)
    if request.app.state.manager.get(task_id) is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    path = settings.data_dir / "tasks" / task_id / "understanding" / "manifest.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="此任务尚无素材理解报告")
    return json.loads(path.read_text(encoding="utf-8"))


async def understanding_artifact(request: Request, task_id: str, artifact: str) -> FileResponse:
    settings = request.app.state.settings
    _check_auth(request, settings)
    if request.app.state.manager.get(task_id) is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    folder = (settings.data_dir / "tasks" / task_id / "understanding").resolve()
    path = (folder / artifact).resolve()
    try:
        path.relative_to(folder)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="预处理产物不存在") from exc
    if not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".wav", ".mp3", ".ogg"}:
        raise HTTPException(status_code=404, detail="预处理产物不存在")
    return FileResponse(path, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


async def task_artifact(request: Request, task_id: str, artifact: str):
    settings = request.app.state.settings
    _check_auth(request, settings)
    if request.app.state.manager.get(task_id) is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    folder = (settings.data_dir / "tasks" / task_id).resolve()
    path = (folder / artifact).resolve()
    try:
        path.relative_to(folder)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="任务文件不存在") from exc
    if not path.is_file() or path.suffix.lower() not in {".json", ".jpg", ".jpeg", ".png", ".webp", ".mp4", ".webm", ".mov", ".wav", ".mp3", ".ogg"}:
        raise HTTPException(status_code=404, detail="任务文件不存在")
    if path.suffix.lower() == ".json":
        return JSONResponse(safe_json(json.loads(path.read_text(encoding="utf-8"))),
                            headers={"Content-Disposition": f'attachment; filename="{path.name}"'})
    return FileResponse(path, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/tasks/{task_id}/detail', task_detail, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/tasks/{task_id}/understanding', understanding_report, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/tasks/{task_id}/understanding/artifacts/{artifact:path}', understanding_artifact, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/tasks/{task_id}/files/{artifact:path}', task_artifact, methods=["GET"], include_in_schema=False)

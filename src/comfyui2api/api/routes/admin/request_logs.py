from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.core.audit import enrich_detail


def _request_log_ids(payload: Any) -> list[str]:
    if not isinstance(payload, dict) or not isinstance(payload.get("ids"), list):
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_INVALID", "message": "请求日志 ID 必须放在 ids 数组中"},
        )
    ids: list[str] = []
    for value in payload["ids"]:
        item = str(value or "").strip()
        if item and item not in ids:
            ids.append(item)
    if not ids:
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_EMPTY", "message": "至少选择一条请求日志"},
        )
    if len(ids) > 500:
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_TOO_MANY", "message": "一次最多处理 500 条请求日志"},
        )
    return ids


def _remove_export_file(path: str) -> None:
    Path(path).unlink(missing_ok=True)




from comfyui2api.services.archives import export_logs


async def admin_requests(request: Request, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    settings = request.app.state.settings
    _check_auth(request, settings)
    return {"data": request.app.state.admin.list_request_logs(limit, offset)}


async def delete_admin_requests(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    _check_auth(request, settings)
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_INVALID", "message": "请求日志操作参数无效"},
        ) from exc
    ids = _request_log_ids(payload)
    deleted = request.app.state.admin.delete_request_logs(ids)
    return {
        "deleted": deleted,
        "count": len(deleted),
        "requested": len(ids),
        "message": "请求日志记录已永久删除，原始任务、素材、产物和事件数据仍已保留",
    }


async def export_admin_requests(request: Request) -> FileResponse:
    settings = request.app.state.settings
    _check_auth(request, settings)
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_INVALID", "message": "请求日志导出参数无效"},
        ) from exc
    ids = _request_log_ids(payload)
    records = request.app.state.admin.request_log_exports(ids)
    if not records:
        raise HTTPException(status_code=404, detail="没有可导出的请求日志")

    archive_path = export_logs(settings, request.app.state.admin, request.app.state.manager.store, records)
    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename="request-logs.zip",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(_remove_export_file, str(archive_path)),
    )


async def admin_request(request: Request, log_id: str) -> dict[str, Any]:
    settings = request.app.state.settings
    _check_auth(request, settings)
    detail = request.app.state.admin.get_request_log(log_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="请求日志不存在")
    detail = enrich_detail(detail, settings.data_dir)
    if detail.get("task_id"):
        detail["events"] = request.app.state.manager.store.events(detail["task_id"])
    return detail


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/requests', admin_requests, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/requests', delete_admin_requests, methods=["DELETE"], include_in_schema=False)
    router.add_api_route('/admin/requests/export', export_admin_requests, methods=["POST"], response_class=FileResponse, include_in_schema=False)
    router.add_api_route('/admin/requests/{log_id}', admin_request, methods=["GET"], include_in_schema=False)

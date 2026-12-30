from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.core.exceptions import ComfyUIError
from comfyui2api.generation.manager import TaskManager


async def admin_health(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    _check_auth(request, settings)
    manager: TaskManager = request.app.state.manager
    try:
        system = await manager.comfy.system_stats()
        comfy = {"ok": True, "system": system.get("system", {}), "devices": system.get("devices", [])}
    except ComfyUIError as exc:
        comfy = {"ok": False, "code": exc.code, "message": str(exc)}
    return {"service": "comfyui2api", "comfyui": comfy, "counts": request.app.state.admin.counts()}


async def comfyui_instance_health(request: Request, instance_id: str):
    _check_auth(request, request.app.state.settings)
    instance = request.app.state.admin.get_with_secrets("comfyui_instances", instance_id)
    if not instance:
        raise HTTPException(status_code=404, detail="ComfyUI 实例不存在")
    from comfyui2api.services.instances import check_health
    return await check_health(request.app.state.settings, request.app.state.manager.comfy._transport, instance)


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/health', admin_health, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/comfyui-instances/{instance_id}/health', comfyui_instance_health, methods=["GET"], include_in_schema=False)

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from comfyui2api.api.security import require_auth as _check_auth


async def comfyui_instance_health(request: Request, instance_id: str):
    _check_auth(request, request.app.state.settings)
    instance = request.app.state.admin.get_with_secrets("comfyui_instances", instance_id)
    if not instance or ("comfyui-instances" in request.url.path and instance["kind"] != "comfyui"):
        raise HTTPException(status_code=404, detail="ComfyUI 实例不存在")
    from comfyui2api.services.instances import check_health
    return await check_health(request.app.state.settings, request.app.state.manager.comfy._transport, instance)


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/generation-backends/{instance_id}/health', comfyui_instance_health, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/comfyui-instances/{instance_id}/health', comfyui_instance_health, methods=["GET"], include_in_schema=False)

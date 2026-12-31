from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from comfyui2api.core.exceptions import ComfyUIError
from comfyui2api.generation.manager import TaskManager


async def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "comfyui2api", "version": "1.0.0"}


async def readyz(request: Request) -> dict[str, Any]:
    manager: TaskManager = request.app.state.manager
    admin = request.app.state.admin
    if not manager.settings.seed_comfyui_models or any(item["kind"] == "tela" for item in admin.list_backends()):
        from comfyui2api.services.instances import ready_backend
        ready = await ready_backend(manager)
        if not ready:
            raise HTTPException(status_code=503, detail={"code": "BACKEND_UNAVAILABLE", "message": "没有可用的生成后端"})
        return {"status": "ready", "service": "comfyui2api", "backend": ready}
    try:
        system = await manager.comfy.system_stats()
    except ComfyUIError as exc:
        raise HTTPException(status_code=503, detail={"code": exc.code, "message": str(exc)}) from exc
    return {"status": "ready", "service": "comfyui2api", "comfyui": system.get("system", {})}


def register(router: APIRouter) -> None:
    router.add_api_route('/healthz', healthz, methods=["GET"])
    router.add_api_route('/readyz', readyz, methods=["GET"])

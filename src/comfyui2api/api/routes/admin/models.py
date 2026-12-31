from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.core.exceptions import ConfigurationConflict
from comfyui2api.services.admin import AdminStore

_CONFIG_TABLES: dict[str, str] = {
    "comfyui-instances": "comfyui_instances",
    "generation-backends": "comfyui_instances",
    "generation-models": "video_models",
    "llm-providers": "llm_providers",
    "video-models": "video_models",
    "model-guides": "model_guides",
}


def _admin_secret_payload(admin: AdminStore, table: str, item_id: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    merged = dict(payload)
    if item_id and table in {"llm_providers", "video_models"}:
        current = admin.get_raw(table, item_id) or {}
        if table == "llm_providers" and not str(merged.get("api_key") or "").strip():
            merged["api_key"] = current.get("api_key", "")
        if table == "video_models" and not str(merged.get("comfyui_token") or "").strip():
            merged["comfyui_token"] = current.get("comfyui_token", "")
    return merged


async def _configuration_payload(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, {"code": "CONFIG_INVALID", "message": "配置请求必须是有效的 JSON"}) from exc
    if not isinstance(payload, dict):
        raise HTTPException(422, {"code": "CONFIG_INVALID", "message": "配置请求必须是 JSON 对象"})
    return payload




def config_list_route(table: str, list_method: Callable[[AdminStore], list[dict[str, Any]]]):
    async def handler(request: Request) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        return {"data": list_method(request.app.state.admin)}
    return handler

def register(router: APIRouter) -> None:
    for route_name, table in _CONFIG_TABLES.items():
        _register_table(router, route_name, table)


def _legacy_guard(route_name, admin, table, item_id=None, payload=None):
    if route_name not in {"comfyui-instances", "video-models"}:
        return
    if payload and (payload.get("kind") == "tela" or "plans" in payload):
        raise HTTPException(422, detail="请通过生成后端和生成模型接口管理 Tela")
    current = admin.get(table, item_id) if item_id else None
    if current and (current.get("kind") == "tela" or current.get("plans")):
        raise HTTPException(404, detail="配置不存在")


def _register_table(router: APIRouter, route_name: str, table: str) -> None:
    list_method = {
        "comfyui_instances": AdminStore.list_comfyui_instances,
        "llm_providers": AdminStore.list_llm_providers,
        "video_models": AdminStore.list_video_models,
        "model_guides": AdminStore.list_guides,
    }[table]
    if route_name == "generation-backends":
        list_method = AdminStore.list_backends
    if route_name == "video-models":
        def list_method(admin):
            return [m for m in admin.list_video_models() if not m.get("plans")]
    router.add_api_route(f"/admin/{route_name}", config_list_route(table, list_method), include_in_schema=False, methods=["GET"], name=f"list_{route_name}", operation_id=f"list_{route_name}")

    async def create_config(request: Request) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        payload = await _configuration_payload(request)
        try:
            requested_id = str(payload.get("id") or "").strip()
            _legacy_guard(route_name, request.app.state.admin, table, requested_id, payload)
            if table == "comfyui_instances" and requested_id and request.app.state.admin.get(table, requested_id):
                raise HTTPException(status_code=409, detail="实例 ID 已存在")
            if table == "llm_providers" and requested_id and request.app.state.admin.get(table, requested_id):
                raise HTTPException(status_code=409, detail="LLM 提供商 ID 已存在")
            return request.app.state.admin.upsert(table, payload)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "CONFIG_INVALID", "message": str(exc)}) from exc

    async def update_config(request: Request, item_id: str) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        payload = await _configuration_payload(request)
        _legacy_guard(route_name, request.app.state.admin, table, item_id, payload)
        try:
            if table == "comfyui_instances" and not request.app.state.admin.get(table, item_id):
                raise HTTPException(status_code=404, detail="ComfyUI 实例不存在")
            if table == "llm_providers" and not request.app.state.admin.get(table, item_id):
                raise HTTPException(status_code=404, detail="LLM 提供商不存在")
            return request.app.state.admin.upsert(table, _admin_secret_payload(request.app.state.admin, table, item_id, payload), item_id)
        except ValueError as exc:
            status_code = 409 if isinstance(exc, ConfigurationConflict) or "已存在" in str(exc) else 422
            raise HTTPException(status_code=status_code, detail={"code": "CONFIG_INVALID", "message": str(exc)}) from exc

    async def delete_config(request: Request, item_id: str) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        _legacy_guard(route_name, request.app.state.admin, table, item_id)
        try:
            return {"deleted": request.app.state.admin.delete(table, item_id), "id": item_id}
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"code": "CONFIG_IN_USE", "message": str(exc)}) from exc

    async def get_config(request: Request, item_id: str):
        _check_auth(request, request.app.state.settings)
        _legacy_guard(route_name, request.app.state.admin, table, item_id)
        item = request.app.state.admin.get(table, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="配置不存在")
        if table == "comfyui_instances":
            from comfyui2api.services.instances import references
            item["models"] = references(request.app.state.admin, item_id)
        return item

    router.add_api_route(f"/admin/{route_name}/{{item_id}}", get_config, include_in_schema=False, methods=["GET"], name=f"get_{route_name}", operation_id=f"get_{route_name}")

    router.add_api_route(f"/admin/{route_name}", create_config, include_in_schema=False, methods=["POST"], name=f"create_{route_name}", operation_id=f"create_{route_name}")
    router.add_api_route(f"/admin/{route_name}/{{item_id}}", update_config, include_in_schema=False, methods=["PATCH"], name=f"patch_{route_name}", operation_id=f"patch_{route_name}")
    router.add_api_route(f"/admin/{route_name}/{{item_id}}", update_config, include_in_schema=False, methods=["PUT"], name=f"put_{route_name}", operation_id=f"put_{route_name}")
    router.add_api_route(f"/admin/{route_name}/{{item_id}}", delete_config, include_in_schema=False, methods=["DELETE"], name=f"delete_{route_name}", operation_id=f"delete_{route_name}")

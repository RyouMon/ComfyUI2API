from __future__ import annotations

import json
import re
from typing import Any

from fastapi import Request

from comfyui2api.core.exceptions import ComfyUIError
from comfyui2api.mcp.catalog import SERVER_VERSION
from comfyui2api.mcp.tools.common import (
    _build_task_details_payload,
    _enrich_task,
    _opt_bool,
    _opt_str,
    _tool_error,
    _tool_success,
)
from comfyui2api.services.instances import check_health as check_instance_health
from comfyui2api.services.instances import ready_backend
from comfyui2api.services.task_queries import task_view
from comfyui2api.workflows.model_catalog import public_model
from comfyui2api.workflows.variants import resolve_model, variants


def _compact_model(descriptor: dict[str, Any]) -> dict[str, Any]:
    caps = descriptor.get("capabilities") or {}
    summary: dict[str, Any] = {
        "id": descriptor["id"],
        "base_model_id": descriptor.get("base_model_id"),
        "name": descriptor["name"],
        "type": descriptor["type"],
        "description": descriptor.get("description", ""),
        "context_ir": descriptor.get("context_ir"),
        "modes": caps.get("modes", []),
        "ratios": caps.get("ratios", []),
        "resolutions": caps.get("resolutions", []),
        "defaults": caps.get("defaults", {}),
        "workflows": [w["id"] for w in descriptor.get("workflows") or []],
    }
    if descriptor["type"] == "image":
        summary["max_images"] = caps.get("max_images", 0)
        summary["max_n"] = (caps.get("n") or {}).get("max", 1)
        summary["negative_prompt"] = caps.get("negative_prompt", False)
        summary["mask"] = caps.get("mask", False)
        summary["output_formats"] = caps.get("output_formats", [])
    else:
        summary["duration"] = caps.get("duration")
        summary["max_reference_images"] = caps.get("max_reference_images", 0)
        summary["max_reference_videos"] = caps.get("max_reference_videos", 0)
        summary["max_reference_audios"] = caps.get("max_reference_audios", 0)
        summary["sampling_profiles"] = caps.get("sampling_profiles", [])
        summary["audio"] = caps.get("audio")
    params_props = (descriptor.get("parameters_schema") or {}).get("properties") or {}
    if params_props:
        summary["parameter_keys"] = sorted(params_props.keys())
    return summary


async def _build_health_payload(request: Request, include_instances: bool = True) -> dict[str, Any]:
    manager = request.app.state.manager
    admin = request.app.state.admin
    settings = request.app.state.settings
    backends = admin.list_backends()
    if not settings.seed_comfyui_models or any(item.get("kind") == "tela" for item in backends):
        return await _generation_health(manager, backends, include_instances)
    try:
        system = await manager.comfy.system_stats()
        primary = {"ok": True, "system": system.get("system", {}), "devices": system.get("devices", [])}
    except ComfyUIError as exc:
        primary = {"ok": False, "code": exc.code, "message": str(exc)}

    payload: dict[str, Any] = {
        "service": "comfyui2api",
        "version": SERVER_VERSION,
        "status": "ready" if primary.get("ok") else "degraded",
        "comfyui": primary,
        "counts": admin.counts(),
    }
    if include_instances:
        instances_status = []
        for item in admin.list_comfyui_instances():
            if not item.get("enabled"):
                continue
            full = admin.get_with_secrets("comfyui_instances", item["id"])
            if not full:
                continue
            health = await check_instance_health(settings, manager.comfy._transport, full)
            instances_status.append(
                {
                    "id": item["id"],
                    "name": item.get("name", item["id"]),
                    **health,
                }
            )
        payload["instances"] = instances_status
    return payload


async def _backend_checks(manager, backends):
    results = {}
    for item in backends:
        if not item.get("enabled"):
            continue
        full = manager.admin.get_with_secrets("comfyui_instances", item["id"])
        if full:
            health = await check_instance_health(manager.settings, manager.comfy._transport, full)
            results[item["id"]] = {"id": item["id"], "name": item["name"], "kind": item["kind"], **health}
    return results


async def _generation_health(manager, backends, include_instances):
    results = await _backend_checks(manager, backends) if include_instances else {}
    active = await ready_backend(manager, results)
    payload = {
        "service": "comfyui2api", "version": SERVER_VERSION, "counts": manager.admin.counts(),
        "status": "ready" if active else "degraded", "backend": active,
    }
    if include_instances:
        payload["instances"] = [{k: v for k, v in item.items() if k != "models"} for item in results.values()]
    return payload


async def check_health(request, arguments, protocol_version, on_progress):
    include_instances = _opt_bool(arguments, "include_instances", True)
    payload = await _build_health_payload(request, include_instances=include_instances)
    return _tool_success(payload, protocol_version=protocol_version)


async def list_models(request, arguments, protocol_version, on_progress):
    settings = request.app.state.settings
    admin = request.app.state.admin
    media_type = arguments.get("type")
    if media_type is not None and media_type not in {"image", "video"}:
        return _tool_error("VALIDATION_ERROR", "type 仅支持 image 或 video", protocol_version=protocol_version)
    compact = _opt_bool(arguments, "compact", True)
    models = [public_model(p, settings, option) for p, option in variants(admin)]
    filtered = [m for m in models if media_type is None or m["type"] == media_type]
    items = [_compact_model(m) for m in filtered] if compact else filtered
    return _tool_success({"object": "list", "count": len(items), "data": items}, protocol_version=protocol_version)


async def get_model(request, arguments, protocol_version, on_progress):
    settings = request.app.state.settings
    admin = request.app.state.admin
    model_id = _opt_str(arguments, "model_id").strip()
    if not model_id:
        return _tool_error("VALIDATION_ERROR", "必须提供 model_id", protocol_version=protocol_version)
    profile, option = resolve_model(admin, model_id)
    if not profile or not profile.get("enabled"):
        return _tool_error("MODEL_NOT_FOUND", f"模型不存在或已停用：{model_id}", protocol_version=protocol_version)
    result = public_model(profile, settings, option)
    result["id"] = model_id
    return _tool_success(result, protocol_version=protocol_version)


async def _read_resource(request: Request, uri: str) -> dict[str, Any]:
    settings = request.app.state.settings
    admin = request.app.state.admin
    manager = request.app.state.manager

    if uri == "comfyui2api://health":
        data = await _build_health_payload(request, include_instances=True)
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2, default=str)}]}

    if uri == "comfyui2api://models":
        models = [public_model(p, settings, option) for p, option in variants(admin)]
        data = {"object": "list", "data": models}
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2, default=str)}]}

    model_match = re.fullmatch(r"comfyui2api://models/([A-Za-z0-9._:-]+)", uri)
    if model_match:
        model_id = model_match.group(1)
        profile, option = resolve_model(admin, model_id)
        if not profile or not profile.get("enabled"):
            raise ValueError(f"模型不存在或已停用：{model_id}")
        result = public_model(profile, settings, option)
        result["id"] = model_id
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(result, ensure_ascii=False, indent=2, default=str)}]}

    task_match = re.fullmatch(r"comfyui2api://tasks/([A-Za-z0-9_-]+)(/details)?", uri)
    if task_match:
        task_id, is_details = task_match.group(1), bool(task_match.group(2))
        row = manager.get(task_id)
        if not row or row.get("deleted"):
            raise ValueError(f"任务不存在或已删除：{task_id}")
        data = _build_task_details_payload(request, row) if is_details else _enrich_task(request, task_view(row))
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2, default=str)}]}

    raise ValueError(f"未知的资源 URI：{uri}")

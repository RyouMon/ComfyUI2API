from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response

from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.services.admin import AdminStore


async def admin_bootstrap(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    admin: AdminStore = request.app.state.admin
    _check_auth(request, settings)
    from comfyui2api.workflows.presets import model_presets
    from comfyui2api.workflows.variants import llm_options
    providers = {p["id"]: p for p in admin.list_llm_providers()}
    models = [{**p, "ir_llms": llm_options(p, providers)} for p in admin.list_video_models()]
    return {"service": settings.service_name, "version": "1.0.0", "counts": admin.counts(), "comfyuiInstances": admin.list_comfyui_instances(), "llmProviders": list(providers.values()), "videoModels": models, "modelPresets": model_presets(), "skills": admin.list_skills(), "systemPrompts": admin.list_system_prompts(), "modelGuides": admin.list_guides(), "maxMediaBytes": settings.max_media_bytes, "understandingDefaults": {"vision_provider_id": settings.media_vision_provider_id, "asr_provider_id": settings.media_asr_provider_id, "asr_model": settings.media_asr_model}}


async def export_toonflow(request: Request):
    settings = request.app.state.settings
    _check_auth(request, settings)
    from comfyui2api.integrations.toonflow import render_toonflow
    return Response(render_toonflow(request.app.state.admin, settings), media_type="text/plain; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="mediaGateway.ts"'})


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/bootstrap', admin_bootstrap, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/export/toonflow.ts', export_toonflow, methods=["GET"], response_model=None, include_in_schema=False)

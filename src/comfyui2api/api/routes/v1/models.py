"""The production v1 contract shared by image and video clients."""
from __future__ import annotations

from typing import Literal

from fastapi import Request

from comfyui2api.api.deps import authenticate, fail, public_router
from comfyui2api.schemas.models import ModelDescriptor, ModelList
from comfyui2api.workflows.model_catalog import public_model
from comfyui2api.workflows.variants import (
    resolve_model,
    variants,
)

router = public_router()

@router.get("/v1/models", tags=["模型目录"], response_model=ModelList, summary="列出图片与视频模型")
async def list_models(request: Request, type: Literal["image", "video"] | None = None):
    authenticate(request)
    models = [public_model(p, request.app.state.settings, option) for p, option in variants(request.app.state.admin)]
    return {"object": "list", "data": [m for m in models if type is None or m["type"] == type]}

@router.get("/v1/models/{model_id}", tags=["模型目录"], response_model=ModelDescriptor, summary="查看模型能力")
async def get_model(request: Request, model_id: str):
    authenticate(request)
    profile, option = resolve_model(request.app.state.admin, model_id)
    if not profile or not profile.get("enabled"):
        fail(404, "MODEL_NOT_FOUND", "模型不存在或已停用")
    try:
        result = public_model(profile, request.app.state.settings, option)
    except ValueError as exc:
        fail(404, "MODEL_NOT_FOUND", str(exc))
    result["id"] = model_id
    return result

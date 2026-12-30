"""The production v1 contract shared by image and video clients."""
from __future__ import annotations

from fastapi import Header, Request, Response

from comfyui2api.api.deps import public_router, submit
from comfyui2api.schemas.common import ErrorResponse
from comfyui2api.schemas.images import ImageGenerationRequest
from comfyui2api.schemas.tasks import (
    Task,
)

router = public_router()

@router.post("/v1/images/generations", tags=["图片生成"], response_model=Task, status_code=202, summary="创建图片生成任务", responses={200: {"model": Task}, 409: {"model": ErrorResponse}, 410: {"model": ErrorResponse}})
async def create_image(request: Request, response: Response, body: ImageGenerationRequest, idempotency_key: str = Header(min_length=1, max_length=200)):
    return await submit(request, response, body, "image", idempotency_key)

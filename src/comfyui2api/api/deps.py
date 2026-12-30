"""Task visibility for HTTP consumers. Idempotency checks still need tombstones."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPBearer

from comfyui2api.api.security import require_auth
from comfyui2api.schemas.common import ErrorResponse


def get_row(request: Request, task_id: str, *, video_only: bool = False) -> dict[str, Any]:
    require_auth(request)
    row = request.app.state.manager.get(task_id)
    if row and not row.get("deleted") and (not video_only or row["object"] == "video"):
        return row
    if video_only:
        # Keep the original video endpoints' HTTP_404 error envelope.
        raise HTTPException(404, detail="视频任务不存在")
    raise HTTPException(404, detail={"code": "TASK_NOT_FOUND", "message": "任务不存在或已删除"})


security = HTTPBearer(auto_error=False, scheme_name="GatewayBearer")
def public_router() -> APIRouter:
    return APIRouter(dependencies=[Depends(security)], responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})


def fail(status: int, code: str, message: str):
    raise HTTPException(status, detail={"code": code, "message": message})


def authenticate(request: Request):
    require_auth(request, request.app.state.settings)



from comfyui2api.services.acceptance import GenerationError, accept
from comfyui2api.services.idempotency import gateway_origins


async def submit(request, response, body, kind, key):
    authenticate(request)
    state = request.app.state
    origins = gateway_origins(str(request.base_url), request.headers)
    try:
        view, replay = await accept(state.manager, state.admin, state.settings, body, kind, key, origins, request.url.path)
    except GenerationError as exc:
        fail(exc.status_code, exc.code, str(exc))
    if replay:
        response.status_code = 200
    else:
        response.headers["Location"] = f"/v1/tasks/{view['id']}"
        response.headers["Retry-After"] = "2"
    response.headers["Idempotency-Replayed"] = "true" if replay else "false"
    return view

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.services.guides import official_text


async def official_skill_file(request: Request, skill_id: str, artifact: str):
    _check_auth(request, request.app.state.settings)
    if not skill_id:
        raise HTTPException(status_code=404, detail="技能文件不存在")
    try:
        return Response(official_text(skill_id, artifact), media_type="text/plain; charset=utf-8")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/skills/{skill_id}/files/{artifact:path}', official_skill_file, methods=["GET"], include_in_schema=False)

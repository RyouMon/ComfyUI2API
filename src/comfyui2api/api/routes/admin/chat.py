from __future__ import annotations

import asyncio
import mimetypes
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from comfyui2api.api.media import ChatPreview, media_file, preview_response
from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.media.thumbnails import media_digest


async def chat_state(request: Request) -> dict[str, Any]:
    _check_auth(request, request.app.state.settings)
    return request.app.state.admin.chat_state(request.app.state.settings)


async def append_chat_pair(request: Request, session_id: str) -> dict[str, Any]:
    _check_auth(request, request.app.state.settings)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="会话消息请求必须是对象")
    try:
        message = request.app.state.admin.append_chat_pair(
            session_id,
            payload.get("user") or {},
            payload.get("assistant") or {},
            request.app.state.settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"message": message}


async def update_chat_message(request: Request, session_id: str, message_id: str) -> dict[str, Any]:
    _check_auth(request, request.app.state.settings)
    payload = await request.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
        raise HTTPException(status_code=422, detail="会话消息请求必须包含 message 对象")
    try:
        message = request.app.state.admin.update_chat_message(
            session_id,
            message_id,
            payload["message"],
            request.app.state.settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if message is None:
        raise HTTPException(status_code=404, detail="会话消息不存在")
    return {"message": message}


async def update_chat_session(request: Request, session_id: str) -> dict[str, Any]:
    _check_auth(request, request.app.state.settings)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="会话更新请求必须是对象")
    try:
        session = request.app.state.admin.update_chat_thread(session_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"thread": session}


async def chat_message_media(
    request: Request, session_id: str, message_id: str, artifact: str, preview: ChatPreview = None
) -> Response:
    _check_auth(request, request.app.state.settings)
    path = request.app.state.admin.chat_media_path(
        session_id, message_id, artifact, request.app.state.settings
    )
    if path is None:
        raise HTTPException(status_code=404, detail="会话素材不存在")
    if request.method == "HEAD":
        async with request.app.state.thumbnail_slots:
            digest = await asyncio.to_thread(media_digest, path)
        headers = {"X-Media-SHA256": digest, "Cache-Control": "no-store", "Content-Length": str(path.stat().st_size)}
        return Response(headers=headers)
    if preview:
        mime_type = mimetypes.guess_type(path.name)[0] or ""
        return await preview_response(request, path, preview, video=mime_type.startswith("video/"))
    return media_file(request, path)


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/chat/state', chat_state, methods=["GET"], include_in_schema=False)
    router.add_api_route('/admin/chat/sessions/{session_id}/messages/pair', append_chat_pair, methods=["POST"], include_in_schema=False)
    router.add_api_route('/admin/chat/sessions/{session_id}/messages/{message_id}', update_chat_message, methods=["PATCH"], include_in_schema=False)
    router.add_api_route('/admin/chat/sessions/{session_id}', update_chat_session, methods=["PATCH"], include_in_schema=False)
    router.add_api_route('/admin/chat/sessions/{session_id}/messages/{message_id}/media/{artifact:path}', chat_message_media, methods=["GET", "HEAD"], include_in_schema=False)

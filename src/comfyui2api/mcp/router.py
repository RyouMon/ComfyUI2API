from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from comfyui2api.mcp.catalog import (
    DEFAULT_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
)
from comfyui2api.mcp.protocol import _dispatch_single, _jsonrpc_error
from comfyui2api.mcp.sessions import _registry

"""Built-in Model Context Protocol (MCP) server for ComfyUI2API.

Exposes Streamable HTTP at ``/mcp`` (MCP 2025-03-26 / 2025-06-18 / 2025-11-25)
and legacy HTTP+SSE compatibility at ``/mcp/sse`` + ``/mcp/messages``
(MCP 2024-11-05), sharing the gateway's long-lived API-key / session auth,
durable TaskManager, Context IR pipeline, and audit log store.
"""


SSE_KEEPALIVE_SECONDS = 12.0


mcp_router = APIRouter(include_in_schema=False)


def _wants_sse_only(accept_header: str) -> bool:
    lowered = accept_header.lower()
    return "text/event-stream" in lowered and "application/json" not in lowered and "*/*" not in lowered


def _allows_sse(accept_header: str) -> bool:
    return "text/event-stream" in accept_header.lower()


def _has_progress_token(payload: Any) -> bool:
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if not isinstance(item, dict) or item.get("method") != "tools/call":
            continue
        params = item.get("params")
        if isinstance(params, dict) and isinstance(params.get("_meta"), dict):
            if params["_meta"].get("progressToken") is not None:
                return True
    return False


def _sse_frame(event: str, data: Any) -> str:
    serialized = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"event: {event}\ndata: {serialized}\n\n"


@mcp_router.post("/mcp")
@mcp_router.post("/mcp/")
async def mcp_post(request: Request) -> Response:
    request.app.state.auth.require(request)
    registry = _registry(request)

    header_version = (request.headers.get("mcp-protocol-version") or "").strip()
    if header_version and header_version not in SUPPORTED_PROTOCOL_VERSIONS:
        return JSONResponse(
            status_code=400,
            content=_jsonrpc_error(None, -32600, f"Unsupported MCP-Protocol-Version: {header_version}"),
        )

    session_id = (request.headers.get("mcp-session-id") or "").strip() or None
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(status_code=400, content=_jsonrpc_error(None, -32700, "Parse error: invalid JSON"))

    is_batch = isinstance(payload, list)
    messages = payload if is_batch else [payload]
    if is_batch and not messages:
        return JSONResponse(status_code=400, content=_jsonrpc_error(None, -32600, "Invalid Request: empty batch"))

    is_init = any(isinstance(m, dict) and m.get("method") == "initialize" for m in messages)
    if session_id and not is_init and registry.is_deleted(session_id):
        return JSONResponse(status_code=404, content=_jsonrpc_error(None, -32001, "MCP session expired or terminated"))

    return await _respond(request, registry, session_id, header_version, payload, is_init)


async def _respond(request, registry, session_id, header_version, payload, is_init):
    is_batch = isinstance(payload, list)
    messages = payload if is_batch else [payload]
    session_state = None if is_init else registry.touch_or_adopt(session_id, header_version or DEFAULT_PROTOCOL_VERSION)
    effective_version = (
        header_version
        or (session_state or {}).get("protocol_version")
        or DEFAULT_PROTOCOL_VERSION
    )

    accept_header = request.headers.get("accept", "")
    stream_sse = _wants_sse_only(accept_header) or (_allows_sse(accept_header) and _has_progress_token(payload))

    if stream_sse:
        return _streaming_response(request, messages, is_batch, effective_version, registry, session_id, is_init)
    return await _json_response(request, messages, is_batch, effective_version, registry, session_id)


def _streaming_response(request, messages, is_batch, effective_version, registry, session_id, is_init):
    out_queue: asyncio.Queue[str | None] = asyncio.Queue()
    preallocated_sid = uuid.uuid4().hex if is_init else None
    if preallocated_sid is not None:
        registry._put(preallocated_sid, effective_version)
    response_headers: dict[str, str] = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    active_sse_sid = preallocated_sid or session_id
    if active_sse_sid:
        response_headers["Mcp-Session-Id"] = active_sse_sid

    async def _notify(note: dict[str, Any]) -> None:
        await out_queue.put(_sse_frame("message", note))

    async def _runner() -> None:
        try:
            responses: list[dict[str, Any]] = []
            current_version = effective_version
            for msg in messages:
                resp_obj, negotiated = await _dispatch_single(
                    request,
                    msg,
                    protocol_version=current_version,
                    on_notification=_notify,
                )
                if negotiated and preallocated_sid is not None:
                    registry._put(preallocated_sid, negotiated)
                    current_version = negotiated
                if resp_obj is not None:
                    responses.append(resp_obj)
            if responses:
                final_payload: Any = responses if is_batch else responses[0]
                await out_queue.put(_sse_frame("message", final_payload))
        finally:
            await out_queue.put(None)

    async def _event_generator():
        task = asyncio.create_task(_runner())
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(out_queue.get(), timeout=SSE_KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if chunk is None:
                    break
                yield chunk
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(_event_generator(), media_type="text/event-stream", headers=response_headers)


async def _json_response(request, messages, is_batch, effective_version, registry, session_id):

    responses: list[dict[str, Any]] = []
    issued_session_id: str | None = None
    for msg in messages:
        resp_obj, negotiated = await _dispatch_single(
            request,
            msg,
            protocol_version=effective_version,
            on_notification=None,
        )
        if negotiated is not None:
            issued_session_id = registry.create(negotiated)
            effective_version = negotiated
        if resp_obj is not None:
            responses.append(resp_obj)

    headers: dict[str, str] = {"Cache-Control": "no-store"}
    active_sid = issued_session_id or session_id
    if active_sid:
        headers["Mcp-Session-Id"] = active_sid

    if not responses:
        return Response(status_code=202, headers=headers)

    body_out: Any = responses if is_batch else responses[0]
    return JSONResponse(status_code=200, content=body_out, headers=headers)


@mcp_router.get("/mcp")
@mcp_router.get("/mcp/")
async def mcp_get(request: Request) -> Response:
    request.app.state.auth.require(request)
    # Per MCP Streamable HTTP specification, returning 405 Method Not Allowed on GET
    # signals cleanly that this server does not push unsolicited out-of-band GET SSE
    # streams (progress notifications stream inline on POST /mcp responses).
    return Response(status_code=405, headers={"Allow": "POST, DELETE"})


@mcp_router.delete("/mcp")
@mcp_router.delete("/mcp/")
async def mcp_delete(request: Request) -> Response:
    request.app.state.auth.require(request)
    session_id = (request.headers.get("mcp-session-id") or "").strip()
    if not session_id:
        return JSONResponse(status_code=400, content={"detail": "Missing Mcp-Session-Id header"})
    registry = _registry(request)
    if registry.is_deleted(session_id):
        return Response(status_code=404)
    registry.delete(session_id)
    return Response(status_code=204)


@mcp_router.get("/mcp/sse")
async def mcp_legacy_sse(request: Request) -> StreamingResponse:
    """Legacy MCP 2024-11-05 HTTP+SSE transport endpoint."""
    request.app.state.auth.require(request)
    registry = _registry(request)
    session_id, queue = registry.open_sse()
    endpoint_url = f"/mcp/messages?session_id={session_id}"

    async def _stream():
        try:
            yield _sse_frame("endpoint", endpoint_url)
            while not getattr(request.app.state.manager, "_stopping", False):
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=SSE_KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if item is None:
                    break
                yield _sse_frame("message", item)
        finally:
            registry.close_sse(session_id)

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@mcp_router.post("/mcp/messages")
async def mcp_legacy_messages(request: Request, session_id: str = Query(..., min_length=1)) -> Response:
    """Message submission endpoint paired with ``GET /mcp/sse``."""
    request.app.state.auth.require(request)
    registry = _registry(request)
    queue = registry.get_sse(session_id)
    if queue is None:
        return JSONResponse(status_code=404, content=_jsonrpc_error(None, -32001, "SSE session not found"))

    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(status_code=400, content=_jsonrpc_error(None, -32700, "Parse error: invalid JSON"))

    is_batch = isinstance(payload, list)
    messages = payload if is_batch else [payload]

    async def _notify(note: dict[str, Any]) -> None:
        await queue.put(note)

    responses: list[dict[str, Any]] = []
    for msg in messages:
        resp_obj, _ = await _dispatch_single(
            request,
            msg,
            protocol_version="2024-11-05",
            on_notification=_notify,
        )
        if resp_obj is not None:
            responses.append(resp_obj)

    if responses:
        await queue.put(responses if is_batch else responses[0])
    return Response(status_code=202, content="Accepted")

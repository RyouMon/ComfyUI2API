from __future__ import annotations

from typing import Any, Awaitable, Callable

from fastapi import HTTPException, Request
from pydantic import ValidationError

from comfyui2api.mcp.catalog import (
    _TOOLS_BY_NAME,
    MCP_INSTRUCTIONS,
    MCP_RESOURCE_TEMPLATES,
    MCP_RESOURCES,
    MCP_TOOLS,
    SERVER_VERSION,
    SUPPORTED_PROTOCOL_VERSION_LATEST,
    SUPPORTED_PROTOCOL_VERSIONS,
)
from comfyui2api.mcp.tools.common import ProgressCallback, _tool_error
from comfyui2api.mcp.tools.discovery import (
    _read_resource,
    check_health,
    get_model,
    list_models,
)
from comfyui2api.mcp.tools.generation import generate_image, generate_video
from comfyui2api.mcp.tools.tasks import (
    cancel_task,
    get_task,
    get_task_details,
    list_tasks,
    retry_task,
    wait_for_task,
)
from comfyui2api.services.acceptance import GenerationError

_HANDLERS = {
    "check_health": check_health,
    "list_models": list_models,
    "get_model": get_model,
    "generate_image": generate_image,
    "generate_video": generate_video,
    "get_task": get_task,
    "wait_for_task": wait_for_task,
    "get_task_details": get_task_details,
    "list_tasks": list_tasks,
    "cancel_task": cancel_task,
    "retry_task": retry_task,
}


async def _execute_tool(
    request: Request,
    name: str,
    arguments: dict[str, Any],
    *,
    protocol_version: str,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:

    try:
        schema_props = (_TOOLS_BY_NAME[name].get("inputSchema") or {}).get(
            "properties"
        ) or {}
        unknown_keys = sorted(set(arguments.keys()) - set(schema_props.keys()))
        if unknown_keys:
            allowed_list = ", ".join(sorted(schema_props.keys()))
            return _tool_error(
                "VALIDATION_ERROR",
                f"不支持的参数：{', '.join(unknown_keys)}（该工具支持的参数为：{allowed_list}）",
                protocol_version=protocol_version,
            )

        return await _HANDLERS[name](request, arguments, protocol_version, on_progress)
    except GenerationError as exc:
        return _tool_error(exc.code, str(exc), protocol_version=protocol_version)
    except ValidationError as exc:
        # Never echo raw media inputs back into LLM context.
        details = [
            {"loc": [str(part) for part in err["loc"]], "message": err["msg"]}
            for err in exc.errors()
        ]
        msg = "; ".join(err["msg"] for err in exc.errors())
        return _tool_error(
            "VALIDATION_ERROR", msg, protocol_version=protocol_version, details=details
        )
    except HTTPException as exc:
        return _http_error(exc, protocol_version)
    except ValueError as exc:
        return _tool_error(
            "VALIDATION_ERROR", str(exc), protocol_version=protocol_version
        )


def _http_error(exc, protocol_version):
    if isinstance(exc.detail, dict):
        code = str(exc.detail.get("code") or f"HTTP_{exc.status_code}")
        message = str(exc.detail.get("message") or exc.detail)
    else:
        code = f"HTTP_{exc.status_code}"
        message = str(exc.detail)
    return _tool_error(code, message, protocol_version=protocol_version)


def _jsonrpc_error(
    request_id: Any, code: int, message: str, data: Any = None
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": err}


def _jsonrpc_result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _negotiate_version(requested: Any) -> str:
    if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return SUPPORTED_PROTOCOL_VERSION_LATEST


def _missing_method(message: dict, req_id: Any, has_id: bool):
    if has_id and ("result" in message or "error" in message):
        return None, None
    return _jsonrpc_error(req_id, -32600, "Invalid Request: missing method"), None


async def _dispatch_single(
    request: Request,
    message: Any,
    *,
    protocol_version: str,
    on_notification: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Handle one JSON-RPC 2.0 object. Returns (response_or_none, new_session_protocol_or_none)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        req_id = message.get("id") if isinstance(message, dict) else None
        return _jsonrpc_error(
            req_id, -32600, "Invalid Request: must be a JSON-RPC 2.0 object"
        ), None

    has_id = "id" in message
    req_id = message.get("id")
    method = message.get("method")

    # Client JSON-RPC response or notification without a request id
    if method is None:
        return _missing_method(message, req_id, has_id)

    if not isinstance(method, str):
        return _jsonrpc_error(
            req_id, -32600, "Invalid Request: method must be a string"
        ), None

    params = message.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return (
            (_jsonrpc_error(req_id, -32602, "Invalid params: expected an object"), None)
            if has_id
            else (None, None)
        )

    if not has_id or method.startswith("notifications/"):
        # Notification (e.g. notifications/initialized, notifications/cancelled)
        return None, None

    return await _dispatch_method(
        request, req_id, method, params, protocol_version, on_notification
    )


async def _dispatch_method(
    request, req_id, method, params, protocol_version, on_notification
):
    if method == "initialize":
        negotiated = _negotiate_version(params.get("protocolVersion"))
        result = {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {
                "name": "comfyui2api",
                "version": SERVER_VERSION,
            },
            "instructions": MCP_INSTRUCTIONS,
        }
        return _jsonrpc_result(req_id, result), negotiated

    if method == "ping":
        return _jsonrpc_result(req_id, {}), None

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": MCP_TOOLS}), None

    if method == "tools/call":
        return await _call_tool(
            request, req_id, params, protocol_version, on_notification
        )
    if method == "resources/list":
        return _jsonrpc_result(req_id, {"resources": MCP_RESOURCES}), None

    if method == "resources/templates/list":
        return _jsonrpc_result(
            req_id, {"resourceTemplates": MCP_RESOURCE_TEMPLATES}
        ), None

    if method == "resources/read":
        return await _resource(request, req_id, params)
    if method == "prompts/list":
        return _jsonrpc_result(req_id, {"prompts": []}), None

    if method == "logging/setLevel":
        return _jsonrpc_result(req_id, {}), None

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}"), None


async def _call_tool(request, req_id, params, protocol_version, on_notification):
    tool_name = params.get("name")
    if not isinstance(tool_name, str) or tool_name not in _TOOLS_BY_NAME:
        return _jsonrpc_error(req_id, -32602, f"Unknown tool: {tool_name}"), None
    arguments = params.get("arguments")
    if arguments is None:
        arguments = {}
    elif not isinstance(arguments, dict):
        return _jsonrpc_error(
            req_id, -32602, "Invalid tool arguments: expected an object"
        ), None

    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    progress_token = meta.get("progressToken")
    progress_cb: ProgressCallback | None = None
    if progress_token is not None and on_notification is not None:

        async def _report(progress: float, total: float, text: str) -> None:
            await on_notification(
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/progress",
                    "params": {
                        "progressToken": progress_token,
                        "progress": progress,
                        "total": total,
                        "message": text,
                    },
                }
            )

        progress_cb = _report

    tool_result = await _execute_tool(
        request,
        tool_name,
        arguments,
        protocol_version=protocol_version,
        on_progress=progress_cb,
    )
    return _jsonrpc_result(req_id, tool_result), None


async def _resource(request, req_id, params):
    uri = params.get("uri")
    if not isinstance(uri, str) or not uri.strip():
        return _jsonrpc_error(
            req_id, -32602, "Invalid params: missing resource uri"
        ), None
    try:
        read_result = await _read_resource(request, uri.strip())
    except ValueError as exc:
        return _jsonrpc_error(req_id, -32002, str(exc), {"uri": uri}), None
    return _jsonrpc_result(req_id, read_result), None

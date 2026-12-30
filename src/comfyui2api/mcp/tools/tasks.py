from __future__ import annotations

import base64
import json

from comfyui2api.generation.manager import TaskStateError
from comfyui2api.mcp.tools.common import (
    _build_task_details_payload,
    _enrich_task,
    _opt_bool,
    _opt_float,
    _opt_str,
    _tool_error,
    _tool_success,
    _wait_for_terminal,
)
from comfyui2api.mcp.tools.previews import _collect_previews
from comfyui2api.services.task_queries import task_view


async def get_task(request, arguments, protocol_version, on_progress):
    manager = request.app.state.manager
    task_id = _opt_str(arguments, "task_id").strip()
    include_preview = _opt_str(arguments, "include_preview", "none")
    row = manager.get(task_id)
    if not row or row.get("deleted"):
        return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
    previews, warnings = await _collect_previews(request, row, include_preview)
    payload = {"task": _enrich_task(request, task_view(row))}
    if warnings:
        payload["preview_warnings"] = warnings
    return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)


async def wait_for_task(request, arguments, protocol_version, on_progress):
    task_id = _opt_str(arguments, "task_id").strip()
    timeout_seconds = _opt_float(arguments, "timeout_seconds", 300.0, minimum=1.0, maximum=3600.0)
    include_preview = _opt_str(arguments, "include_preview", "thumbnail")
    row, timed_out = await _wait_for_terminal(request, task_id, timeout_seconds, on_progress=on_progress)
    final_view = _enrich_task(request, task_view(row))
    previews, warnings = await _collect_previews(request, row, include_preview)
    payload = {"task": final_view, "timed_out": timed_out}
    if warnings:
        payload["preview_warnings"] = warnings
    if final_view["status"] == "failed":
        return {
            **_tool_success(payload, protocol_version=protocol_version, extra_content=previews),
            "isError": True,
        }
    return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)


async def get_task_details(request, arguments, protocol_version, on_progress):
    manager = request.app.state.manager
    task_id = _opt_str(arguments, "task_id").strip()
    row = manager.get(task_id)
    if not row or row.get("deleted"):
        return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
    return _tool_success(_build_task_details_payload(request, row), protocol_version=protocol_version)


async def list_tasks(request, arguments, protocol_version, on_progress):
    manager = request.app.state.manager
    raw_limit = 20 if arguments.get("limit") is None else arguments.get("limit")
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 100:
        return _tool_error("VALIDATION_ERROR", "limit 必须是 1 到 100 之间的整数", protocol_version=protocol_version)
    media_type = arguments.get("type")
    status_filter = arguments.get("status")
    model_filter = arguments.get("model")
    session_id = arguments.get("session_id")
    client_id = arguments.get("client_id")
    cursor = arguments.get("cursor")
    filters = [media_type, status_filter, model_filter, session_id, client_id]
    before = None
    if cursor:
        try:
            saved = json.loads(base64.urlsafe_b64decode(str(cursor)))
            if saved["filters"] != filters:
                raise ValueError()
            before = tuple(saved["before"])
        except Exception:
            return _tool_error("INVALID_CURSOR", "游标无效或筛选条件发生变化", protocol_version=protocol_version)
    rows = manager.store.list_tasks(
        limit=raw_limit + 1,
        before=before,
        media_type=media_type,
        status=status_filter,
        model=model_filter,
        session_id=session_id,
        client_id=client_id,
    )
    more = len(rows) > raw_limit
    rows = rows[:raw_limit]
    next_cursor = (
        base64.urlsafe_b64encode(
            json.dumps({"before": [rows[-1]["created_at"], rows[-1]["id"]], "filters": filters}).encode()
        ).decode()
        if more
        else None
    )
    return _tool_success(
        {
            "object": "list",
            "data": [_enrich_task(request, task_view(r)) for r in rows],
            "next_cursor": next_cursor,
            "has_more": more,
        },
        protocol_version=protocol_version,
    )


async def cancel_task(request, arguments, protocol_version, on_progress):
    manager = request.app.state.manager
    task_id = _opt_str(arguments, "task_id").strip()
    reason = _opt_str(arguments, "reason").strip() or "mcp_request"
    row = manager.get(task_id)
    if not row or row.get("deleted"):
        return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
    updated = await manager.cancel(task_id, reason)
    return _tool_success({"task": _enrich_task(request, task_view(updated))}, protocol_version=protocol_version)


async def retry_task(request, arguments, protocol_version, on_progress):
    manager = request.app.state.manager
    task_id = _opt_str(arguments, "task_id").strip()
    refresh = _opt_bool(arguments, "refresh_media_understanding", False)
    wait = _opt_bool(arguments, "wait", False)
    wait_timeout = _opt_float(arguments, "wait_timeout_seconds", 300.0, minimum=1.0, maximum=3600.0)
    include_preview = _opt_str(arguments, "include_preview", "thumbnail")
    existing = manager.get(task_id)
    if not existing or existing.get("deleted"):
        return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
    try:
        row = await manager.retry(task_id, refresh_media_understanding=refresh)
    except TaskStateError as exc:
        return _tool_error(exc.code, str(exc), protocol_version=protocol_version)
    if row is None:
        return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
    timed_out = False
    if wait:
        row, timed_out = await _wait_for_terminal(request, task_id, wait_timeout, on_progress=on_progress)
    final_view = _enrich_task(request, task_view(row))
    previews, warnings = await _collect_previews(request, row, include_preview if wait else "none")
    payload = {"task": final_view, "waited": wait, "timed_out": timed_out}
    if warnings:
        payload["preview_warnings"] = warnings
    if final_view["status"] == "failed":
        return {
            **_tool_success(payload, protocol_version=protocol_version, extra_content=previews),
            "isError": True,
        }
    return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)

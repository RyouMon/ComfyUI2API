from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Awaitable, Callable

from fastapi import HTTPException, Request

from comfyui2api.generation.manager import TERMINAL_STATUSES
from comfyui2api.services.idempotency import (
    gateway_origins,
)
from comfyui2api.services.task_queries import task_details, task_view

ProgressCallback = Callable[[float, float, str], Awaitable[None]]


def _external_origin(request: Request) -> str:
    origins = gateway_origins(str(request.base_url), request.headers)
    return origins[-1].rstrip("/")


def _internal_origin(request: Request) -> str:
    origins = gateway_origins(str(request.base_url), request.headers)
    return origins[0].rstrip("/")


def _enrich_task(request: Request, task: dict[str, Any]) -> dict[str, Any]:
    origin = _external_origin(request)
    enriched = dict(task)
    outputs = []
    for item in task.get("outputs") or []:
        out = dict(item)
        rel_url = str(out.get("url") or "")
        if rel_url.startswith("/"):
            out["full_url"] = f"{origin}{rel_url}"
            out["download_url"] = f"{origin}{rel_url}?download=true"
            if out.get("type") in {"image", "video"}:
                out["thumbnail_url"] = f"{origin}{rel_url}?thumbnail=true"
        outputs.append(out)
    enriched["outputs"] = outputs
    enriched["task_url"] = f"{origin}/v1/tasks/{task['id']}"
    enriched["details_url"] = f"{origin}/v1/tasks/{task['id']}/details"
    return enriched


async def _wait_for_terminal(
    request: Request,
    task_id: str,
    timeout_seconds: float,
    on_progress: ProgressCallback | None = None,
) -> tuple[dict[str, Any], bool]:
    """Wait until a task reaches a terminal status or timeout_seconds elapses.

    Timeout or client disconnect never cancels the background ComfyUI task.
    """
    settings = request.app.state.settings
    manager = request.app.state.manager
    interval = max(0.01, min(float(settings.event_poll_seconds), float(settings.poll_seconds)))
    deadline = time.monotonic() + max(0.1, float(timeout_seconds))
    last_marker: tuple[Any, ...] | None = None

    while True:
        row = manager.get(task_id)
        if row is None or row.get("deleted"):
            raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND", "message": "任务不存在或已删除"})
        view = task_view(row)
        marker = (view["status"], view["stage"], view.get("progress"))
        if on_progress is not None and marker != last_marker:
            last_marker = marker
            pct = _progress_percent(view)
            await on_progress(pct, 100.0, f"{task_id}: {view['status']} ({view['stage']})")
        if row["status"] in TERMINAL_STATUSES:
            return row, False
        remaining = deadline - time.monotonic()
        if remaining <= 0 or getattr(manager, "_stopping", False):
            return row, True
        await asyncio.sleep(min(interval, remaining))


def _progress_percent(view):
    return float(view["progress"]) if view.get("progress") is not None else (100.0 if view["status"] == "completed" else 0.0)


def _build_task_details_payload(request: Request, row: dict[str, Any]) -> dict[str, Any]:
    state = request.app.state
    detail = task_details(row, state.settings, state.manager.store.events(row["id"]), str(request.base_url))
    detail["task"] = _enrich_task(request, detail["task"])
    origin = _external_origin(request)
    for item in detail["inputs"]:
        if str(item.get("url") or "").startswith("/"):
            item["full_url"] = f"{origin}{item['url']}"
    return detail


def _tool_success(
    payload: dict[str, Any],
    *,
    protocol_version: str,
    extra_content: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    content: list[dict[str, Any]] = [
        {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2, default=str)}
    ]
    if extra_content:
        content.extend(extra_content)
    result: dict[str, Any] = {"content": content, "isError": False}
    if protocol_version >= "2025-06-18":
        result["structuredContent"] = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
    return result


def _tool_error(
    code: str,
    message: str,
    *,
    protocol_version: str,
    details: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    error_obj: dict[str, Any] = {"code": code, "message": message}
    if details:
        error_obj["details"] = details
    payload = {"error": error_obj}
    result: dict[str, Any] = {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        "isError": True,
    }
    if protocol_version >= "2025-06-18":
        result["structuredContent"] = payload
    return result


def _opt_bool(arguments: dict[str, Any], key: str, default: bool) -> bool:
    val = arguments.get(key)
    if val is None:
        return default
    if not isinstance(val, bool):
        raise ValueError(f"参数 {key} 必须是布尔值")
    return val


def _opt_float(
    arguments: dict[str, Any],
    key: str,
    default: float,
    *,
    minimum: float = 0.1,
    maximum: float = 3600.0,
) -> float:
    val = arguments.get(key)
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"参数 {key} 必须是数字")
    fval = float(val)
    if not minimum <= fval <= maximum:
        raise ValueError(f"参数 {key} 必须在 {minimum:g} 到 {maximum:g} 之间")
    return fval


def _opt_str(arguments: dict[str, Any], key: str, default: str = "") -> str:
    val = arguments.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f"参数 {key} 必须是字符串")
    return val

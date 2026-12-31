"""Confirm per-prompt cancellation and map the outcome to durable task fields."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.core.clock import utc_now

# Bound total wall time across polls, monitor restarts and repeated HTTP calls.
CONFIRMATION_SECONDS = 60


def _remaining(row: dict) -> float:
    started = row.get("cancel_requested_at") or utc_now()
    elapsed = (datetime.fromisoformat(utc_now()) - datetime.fromisoformat(started)).total_seconds()
    return max(0, CONFIRMATION_SECONDS - max(0, elapsed))


async def _confirm(client: ComfyUIClient, pid: str, row: dict) -> str:
    node_id = str(row["request"].get("output_node_id") or "7")
    media_type = row["request"].get("media_type", row["object"])
    delivered = await client.cancel_job(pid)
    for _ in range(20):
        history = await client.history(pid)
        if ComfyUIClient.history_files(history, node_id, media_type):
            return "completed_before_cancel"

        if not await client.queued_after_cancel(pid) and delivered:
            return "confirmed"
        await asyncio.sleep(0.5)
    return "pending"


async def _attempt(row, client_for_request, pid):
    client = await client_for_request(row["request"])
    return await _confirm(client, pid, row)


async def cancellation_outcome(
    row: dict, client_for_request: Callable[[dict], Awaitable[ComfyUIClient]],
) -> dict[str, Any]:
    pid = row.get("comfy_prompt_id")
    if not pid:
        return {"state": "not_submitted"}
    try:
        remaining = _remaining(row)
        if not remaining:
            raise TimeoutError
        state = await asyncio.wait_for(_attempt(row, client_for_request, pid), timeout=remaining)
        return {"state": state, "prompt_id": pid}
    except (TimeoutError, asyncio.TimeoutError):
        return {
            "state": "error", "code": "CANCEL_UNCONFIRMED",
            "message": "未能在时限内确认上游取消，保留原任务 ID 供核实", "prompt_id": pid,
            "expired": True,
        }
    except Exception as exc:
        # Failure to confirm a remote stop does not fail the original task.
        return {
            "state": "error", "code": getattr(exc, "code", "CANCEL_FAILED"),
            "message": str(exc), "prompt_id": pid,
        }


def cancellation_fields(row: dict[str, Any], outcome: dict[str, Any]) -> dict[str, Any]:
    key = "upstream" if row.get("request", {}).get("backend_kind") == "tela" else "comfyui"
    cancellation = {**(row.get("cancellation") or {}), key: outcome}
    fields = {"cancel_json": json.dumps(cancellation)}
    if outcome["state"] in {"not_submitted", "confirmed"}:
        fields.update(status="cancelled", stage="finished", completed_at=utc_now())
    elif outcome.get("expired"):
        fields.update(status="failed", stage="finished", completed_at=utc_now(),
                      error_code=outcome["code"], error_message=outcome["message"])
    elif outcome["state"] in {"completed_before_cancel", "error"}:
        fields["status"] = "running"
    # Pending cancellations stay in cancelling until the monitor resolves them.
    return fields

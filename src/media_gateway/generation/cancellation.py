"""Confirm per-prompt cancellation and map the outcome to durable task fields."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from ..comfy import ComfyUIClient
from ..storage import utc_now


async def _confirm(client: ComfyUIClient, pid: str) -> str:
    delivered = await client.cancel_job(pid)
    for _ in range(20):
        history = await client.history(pid)
        status = history.get("status", {})
        if status.get("completed") and status.get("status_str") in {"success", "completed"}:
            return "completed_before_cancel"

        if not await client.queued_after_cancel(pid) and (delivered or history):
            return "confirmed"
        await asyncio.sleep(0.5)
    return "pending"


async def cancellation_outcome(
    row: dict, client_for_request: Callable[[dict], Awaitable[ComfyUIClient]],
) -> dict[str, str]:
    pid = row.get("comfy_prompt_id")
    if not pid:
        return {"state": "not_submitted"}
    try:
        client = await client_for_request(row["request"])
        return {"state": await _confirm(client, pid), "prompt_id": pid}
    except Exception as exc:
        # Failure to confirm a remote stop does not fail the original task.
        return {
            "state": "error", "code": getattr(exc, "code", "CANCEL_FAILED"),
            "message": str(exc), "prompt_id": pid,
        }


def cancellation_fields(row: dict[str, Any], outcome: dict[str, str]) -> dict[str, Any]:
    cancellation = {**(row.get("cancellation") or {}), "comfyui": outcome}
    fields = {"cancel_json": json.dumps(cancellation)}
    if outcome["state"] in {"not_submitted", "confirmed"}:
        fields.update(status="cancelled", stage="finished", completed_at=utc_now())
    elif outcome["state"] in {"completed_before_cancel", "error"}:
        fields["status"] = "running"
    # Pending cancellations stay in cancelling until the monitor resolves them.
    return fields

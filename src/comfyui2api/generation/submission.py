"""Upstream prompt handoff, recovery and progress shared by all generation paths."""
from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable

from comfyui2api.clients.comfyui import ComfyOutput, ComfyUIClient, ComfyUIError, prompt_in_queue
from comfyui2api.core.clock import utc_now
from comfyui2api.generation.run import TaskRun
from comfyui2api.generation.task_views import TERMINAL_STATUSES


async def _known_prompt(client: ComfyUIClient, pid: str, *, retry: bool, accepted: bool = False) -> bool:
    history = await client.history(pid)
    if not history:
        if prompt_in_queue(await client.queue_status(), pid):
            return True
        # The prompt can leave the queue between the two reads.
        history = await client.history(pid)
    if history:
        # A failed job still proves that an uncertain submission reached ComfyUI.
        # Only an explicit retry may replace it with another job.
        status = history.get("status")
        if retry and isinstance(status, dict):
            return str(status.get("status_str") or "").lower() not in {"error", "failed", "failure"}
        return True
    if accepted:
        raise ComfyUIError("无法核实已受理的任务，请恢复历史后重试或主动重新生成", "COMFYUI_UNAVAILABLE")
    return False


async def ensure_prompt(
    run: TaskRun,
    client: ComfyUIClient,
    build: Callable[[], Awaitable[dict | None]],
    **details: int,
) -> str | None:
    """Resume a persisted prompt without rebuilding or uploading its inputs."""
    async with run.active() as row:
        if not row:
            return None
        pid = row.get("comfy_prompt_id")
    if pid and run.request.get("verify_comfy_prompt_id"):
        if not run.update(stage="waiting_for_backend"):
            return None
        accepted = run.request.get("accepted_prompt_id") == pid
        if not await _known_prompt(client, pid, retry=True, accepted=accepted):
            pid = None
        async with run.active() as active:
            run.request.pop("verify_comfy_prompt_id", None)
            if not active or not run.save_request(comfy_prompt_id=pid):
                return None
    if pid:
        return pid
    graph = await build()
    if graph is None:
        return None
    return await _submit(run, client, graph, details)


async def _submit(run: TaskRun, client: ComfyUIClient, graph: dict, details: dict[str, int]) -> str | None:
    # Cancellation must see the ID actually returned by the server. Keep the lock
    # across the POST, but release it before polling history and queue.
    async with run.active() as active:
        if not active:
            return None
        pid = str(uuid.uuid4())
        if not run.update(comfy_prompt_id=pid, status="running", stage="waiting_for_backend"):
            return None
        receipt = {"requested_prompt_id": pid, "submitted_at": utc_now(), "status": "submitting", **details}
        path = run.folder / "submission.json"
        path.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        try:
            actual = await client.submit(graph, pid)
        except ComfyUIError as exc:
            if exc.code not in {"COMFYUI_TIMEOUT", "COMFYUI_UNAVAILABLE"}:
                raise
            run.update(stage="submission_unknown")
            receipt.update(status="submission_unknown", error=str(exc))
        else:
            pid = actual
            run.request["accepted_prompt_id"] = pid
            run.save_request(comfy_prompt_id=pid, stage="generating")
            receipt.update(status="accepted", prompt_id=pid)
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")

    if receipt["status"] == "submission_unknown" and not await _known_prompt(client, pid, retry=False):
        label = "分片任务" if "chunk_index" in details else "任务"
        raise ComfyUIError(f"无法确认 ComfyUI 已接收{label}，请恢复连接后重试生成", "COMFYUI_UNAVAILABLE")
    return pid


async def wait_for_outputs(
    run: TaskRun, client: ComfyUIClient, pid: str, *, kind: str, completed: int, total: int, chunked: bool = False,
) -> list[ComfyOutput]:
    # Chunked jobs reserve the last 5% for merging. For all other jobs only
    # committing the last asset may report 100%.
    scale = 95 if chunked else 100

    async def progress(value: int) -> None:
        row = run.current()
        if not row or row["status"] in TERMINAL_STATUSES:
            return
        upstream = max(0, min(99, int(value)))
        overall = int(((completed + upstream / 100) / max(1, total)) * scale)
        previous = int(row.get("progress") or 0)
        run.update(progress=min(99, scale, max(previous, overall)), stage="generating")

    return await client.wait_for_video(
        pid,
        progress_callback=progress,
        output_node_id=str(run.request["output_node_id"]),
        media_type=kind,
        should_stop=lambda: (run.current() or {}).get("status") in TERMINAL_STATUSES,
    )

"""Durable handoff and recovery for Tela video jobs and synchronous image renders."""
from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import suppress

from comfyui2api.clients.tela import UNKNOWN, TelaClient, job_error
from comfyui2api.core.exceptions import TelaError
from comfyui2api.core.tela import endpoint_id
from comfyui2api.generation.outputs import image_asset, merged_asset, publish
from comfyui2api.generation.run import TaskRun
from comfyui2api.media.videos import probe_video_info


def connection(admin, request, *, resume=False):
    backend = admin.get_with_secrets("comfyui_instances", request["backend_id"])
    if not backend or backend["kind"] != "tela" or endpoint_id(backend) != request["backend_signature"]:
        raise TelaError("Tela 实例已删除或地址已改变，无法核实原任务", "TELA_INSTANCE_CHANGED")
    if not resume and not backend["enabled"]:
        raise TelaError("Tela 实例已停用", "TELA_DISABLED")
    return backend


def _uncertain():
    return TelaError("无法确认 Tela 是否已受理，请先核查上游任务，再决定是否重新生成", UNKNOWN)


def _submission_error(run, exc):
    if exc.code == UNKNOWN:
        run.update(submission_state="unknown", stage="submission_unknown")
    else:
        run.update(submission_state="rejected")


async def _video_id(run, client):
    async with run.active() as row:
        if not row:
            return None
        if row.get("upstream_job_id"):
            return row["upstream_job_id"]
        if not run.update(submission_state="sending", stage="waiting_for_backend"):
            return None
        try:
            key = await client.submit(run.request, run.folder, run.task_id)
        except TelaError as exc:
            _submission_error(run, exc)
            raise
        run.update(upstream_job_id=key, submission_state="accepted", stage="waiting_for_backend")
        return key


async def _wait_video(run, client, key):
    while True:
        async with run.active() as row:
            if not row:
                return False
        job = await client.status(key)
        state = job["status"]
        if state in {"failed", "cancelled"}:
            run.update(submission_state="rejected")
            raise job_error(job)
        if state == "completed":
            return True
        if state == "in_progress":
            value = max(row["progress"] or 0, min(99, int(job.get("progress") or 0)))
            if row["stage"] != "generating" or value != row["progress"]:
                run.update(stage="generating", progress=value)
        await asyncio.sleep(min(2, run.settings.poll_seconds))


async def _video(run, client):
    key = await _video_id(run, client)
    if not key:
        return
    path = run.folder / "outputs" / "output-1.mp4"
    if not path.exists():
        if not await _wait_video(run, client, key):
            return
        async with run.active() as row:
            if not row or not run.update(stage="saving_outputs", progress=99):
                return
        await client.download(key, path)
    info = await probe_video_info(path)
    if shutil.which("ffprobe") and (not info or not info.get("width")):
        path.unlink(missing_ok=True)
        raise TelaError("Tela 返回的视频无法解码", "TELA_DOWNLOAD_FAILED")

    async def probe(_):
        return info

    asset = await merged_asset(run, path, probe)
    async with run.active() as row:
        if not row or not publish(run, [asset], 1, None):
            return
    try:
        await asyncio.wait_for(client.delete(key), 10)
    except (TelaError, asyncio.TimeoutError):
        logging.getLogger(__name__).warning("Tela cleanup deferred to TTL for %s", run.task_id)


async def _images(run, client, pending, assets):
    total = run.request.get("n", 1)
    for index in range(len(assets), total):
        async with run.active() as row:
            if not row or not run.update(stage="generating", submission_state="sending"):
                return
            operation = asyncio.create_task(client.image(
                run.request, run.folder, index, f"{run.task_id}-{index}", run.settings.task_timeout_seconds,
            ))
            pending[run.task_id] = operation
        try:
            data = await operation
        except asyncio.CancelledError:
            if run.is_cancelled():
                return
            raise
        except TelaError as exc:
            _submission_error(run, exc)
            raise
        finally:
            pending.pop(run.task_id, None)
        async with run.active() as row:
            if not row:
                return
            run.update(stage="saving_outputs")
            assets.append(image_asset(run, data, index))
            if not publish(run, assets, total, None):
                return


async def execute(run: TaskRun, transport, pending):
    row = run.current()
    if row.get("submission_state") in {"sending", "unknown"}:
        run.update(stage="submission_unknown", submission_state="unknown")
        raise _uncertain()
    backend = connection(run.admin, run.request, resume=bool(row.get("upstream_job_id")))
    async with TelaClient(backend, transport) as client:
        if run.request["media_type"] == "video":
            await _video(run, client)
        else:
            await _images(run, client, pending, (row.get("output") or {}).get("assets", []))


async def cancel(row, admin, transport, pending):
    key = row.get("upstream_job_id")
    if not key:
        operation = pending.get(row["id"])
        if operation:
            operation.cancel()
            with suppress(asyncio.CancelledError, TelaError):
                await operation
            return {"state": "confirmed", "scope": "local_connection"}
        if row.get("submission_state") in {"unknown", "sending"}:
            return {"state": "error", "code": UNKNOWN, "message": str(_uncertain()), "expired": True}
        return {"state": "not_submitted"}
    try:
        backend = connection(admin, row["request"], resume=True)
        async with TelaClient(backend, transport, timeout=8) as client:
            job = await client.status(key)
            if job["status"] in {"completed", "failed"}:
                return {"state": "completed_before_cancel", "job_id": key}
            await client.delete(key)
            return {"state": "confirmed", "job_id": key}
    except TelaError as exc:
        return {"state": "error", "job_id": key, "message": str(exc), "code": exc.code}

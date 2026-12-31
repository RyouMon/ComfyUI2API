from __future__ import annotations

import asyncio
import copy
import logging
import uuid
from collections import defaultdict
from typing import Any

from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.core.clock import utc_now
from comfyui2api.core.config import Settings
from comfyui2api.generation import task_audit, tela
from comfyui2api.generation.cancellation import cancellation_fields, cancellation_outcome
from comfyui2api.generation.execution import generate_assets, generate_chunks
from comfyui2api.generation.preparation import prepare_inputs, prepare_prompt
from comfyui2api.generation.retry import prepare_retry
from comfyui2api.generation.run import TaskRun, active_task
from comfyui2api.generation.task_views import TERMINAL_STATUSES, reported_progress, task_payload
from comfyui2api.media.storage import externalize_inline_media
from comfyui2api.media.videos import merge_upscaled_chunks, probe_video_info
from comfyui2api.persistence.admin import AdminRepository
from comfyui2api.persistence.tasks import TaskStore, TaskStoreError
from comfyui2api.prompting.context_ir import run_context_ir
from comfyui2api.prompting.image_ir import run_image_ir

# Keep the original Python import paths available to existing callers.
__all__ = ["TERMINAL_STATUSES", "TaskManager", "TaskStateError", "reported_progress", "task_payload"]


class TaskStateError(RuntimeError):
    def __init__(self, message: str, code: str = "TASK_STATE_CONFLICT"):
        super().__init__(message)
        self.code = code


def _check_tela_retry(row, refresh):
    if row.get("submission_state") in {"sending", "unknown"}:
        raise TaskStateError("提交结果不明，请核实后创建新任务", "UPSTREAM_SUBMISSION_UNKNOWN")
    if refresh and row.get("upstream_job_id") and row.get("submission_state") != "rejected":
        raise TaskStateError("已受理的视频只能恢复原任务，重新编排请创建新任务", "TASK_NOT_RETRYABLE")


class TaskManager:
    def __init__(self, settings: Settings, store: TaskStore, comfy: ComfyUIClient, admin: AdminRepository | None = None):
        self.settings, self.store, self.comfy, self.admin = settings, store, comfy, admin
        self._comfy_clients = {(comfy.base_url, comfy.bearer_token, comfy.auth_mode, comfy.auth_username, comfy.proxy_url, comfy.tls_verify): comfy}
        self.queue = asyncio.Queue()
        self.creation_lock = asyncio.Lock()
        self._locks = defaultdict(asyncio.Condition)
        self._workers = []
        self._ir_tasks = {}
        self._image_requests = {}
        self._resource_locks = defaultdict(asyncio.Lock)
        self._cancel_monitors = {}
        self._failure_writes: set[asyncio.Task] = set()
        self._stopping = False

    async def start(self):
        self.settings.ensure_directories()
        self.store.open()
        await self.comfy.start()
        recovered = self.store.recover_in_progress()
        for task_id in dict.fromkeys(recovered + self.store.queued_ids()):
            await self.queue.put(task_id)
        self._workers = [asyncio.create_task(self._worker(i)) for i in range(self.settings.worker_count)]

    async def stop(self):
        self._stopping = True
        background = [*self._workers, *self._cancel_monitors.values(), *self._failure_writes]
        for worker in background:
            worker.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        for client in self._comfy_clients.values():
            await client.close()
        self.store.close()

    async def _client_for_request(self, request):
        base = str(request.get("comfyui_url") or self.settings.comfyui_base_url).rstrip("/")
        token = str(request.get("comfyui_token") or "")
        auth_mode = str(request.get("comfyui_auth_mode") or "bearer").strip().lower()
        auth_username = str(request.get("comfyui_auth_username") or "comfyui").strip()
        proxy_url = str(request.get("comfyui_proxy_url") or "").strip() or None
        tls_verify = bool(request.get("comfyui_tls_verify", True))
        key = (base, token, auth_mode, auth_username, proxy_url, tls_verify)
        if key not in self._comfy_clients:
            self._comfy_clients[key] = ComfyUIClient(
                self.settings,
                transport=self.comfy._transport,
                base_url=base,
                bearer_token=token,
                auth_mode=auth_mode,
                auth_username=auth_username,
                proxy_url=proxy_url,
                tls_verify=tls_verify,
            )
        client = self._comfy_clients[key]
        await client.start()
        return client

    async def create(self, request, *, task_id=None):
        task_id = task_id or "tsk_" + uuid.uuid4().hex
        # Inline data URLs are decoded before the first SQLite write. This keeps
        # task rows restart-safe without duplicating multi-megabyte media in the
        # database; URL inputs are still downloaded by the worker.
        request = externalize_inline_media(request, self.settings, task_id)
        # Acceptance is durable before downloads, IR, or any upstream submission.
        return self._enqueue(self.store.create(task_id, request))

    def _enqueue(self, row: dict[str, Any]) -> dict[str, Any]:
        # The queue is unbounded. Hand off the committed task before any audit work.
        self.queue.put_nowait(row["id"])
        task_audit.queued(self.admin, row)
        return row

    def get(self, task_id):
        return self.store.get(task_id)

    def is_cancelled(self, task_id):
        row = self.get(task_id)
        return row is not None and row["status"] in {"cancelled", "cancelling"}

    async def watch(self, task_id, cancel_on_disconnect=False):
        # A subscriber never owns or cancels a durable generation task.
        while True:
            row = self.get(task_id)
            if not row:
                return
            yield row
            if row["status"] in TERMINAL_STATUSES:
                return
            await asyncio.sleep(self.settings.event_poll_seconds)

    def _refresh_instance_connection(self, request: dict[str, Any]) -> None:
        instance_id = request.get("comfyui_instance_id")
        if not instance_id or not self.admin:
            return
        instance = self.admin.get_with_secrets("comfyui_instances", str(instance_id))
        if not instance:
            raise TaskStateError("ComfyUI 实例已删除", "COMFYUI_INSTANCE_MISSING")
        if not instance.get("enabled"):
            raise TaskStateError(
                "ComfyUI 实例已停用：" + str(instance.get("name") or instance["id"]),
                "COMFYUI_INSTANCE_DISABLED",
            )
        request["comfyui_instance_name"] = instance.get("name")
        request["comfyui_url"] = str(instance.get("base_url") or request.get("comfyui_url") or "").rstrip("/")
        request["comfyui_token"] = str(instance.get("comfyui_token") or "")
        request["comfyui_auth_mode"] = str(instance.get("auth_mode") or "bearer").strip().lower()
        request["comfyui_auth_username"] = str(instance.get("auth_username") or "comfyui").strip()
        request["comfyui_proxy_url"] = str(instance.get("proxy_url") or "").strip()
        request["comfyui_tls_verify"] = bool(instance.get("tls_verify", True))

    async def retry(self, task_id: str, *, refresh_media_understanding: bool = False):
        async with self._locks[task_id]:
            row = self.get(task_id)
            if not row or row.get("deleted"):
                return None
            if row["status"] != "failed":
                raise TaskStateError("仅失败的任务可以从断点重试", "TASK_NOT_RETRYABLE")
            request = copy.deepcopy(row["request"])
            next_comfy_prompt_id, progress = prepare_retry(
                request, row, refresh_media_understanding=refresh_media_understanding,
            )
            if request.get("backend_kind") == "tela":
                _check_tela_retry(row, refresh_media_understanding)
            original = str(request.get("comfyui_url") or self.settings.comfyui_base_url).rstrip("/")
            self._refresh_instance_connection(request)
            if next_comfy_prompt_id and original != (request.get("comfyui_url") or original).rstrip("/"):
                raise TaskStateError(
                    "ComfyUI 实例地址已变化，无法在新地址核实原任务，请恢复原地址后重试",
                    "COMFYUI_INSTANCE_CHANGED",
                )
            updated = self.store.retry_failed(
                task_id,
                request=request,
                comfy_prompt_id=next_comfy_prompt_id,
                progress=progress,
            )
            if updated is None:
                raise TaskStateError("任务状态已变化，无法重试", "TASK_NOT_RETRYABLE")
            return self._enqueue(updated)

    async def cancel(self, task_id, reason="api_request"):
        async with self._locks[task_id]:
            row, _ = self.store.request_cancel(task_id, reason)
            if not row or row["status"] in TERMINAL_STATUSES:
                return row
            ir = self._ir_tasks.get(task_id)
            if ir and not ir.done():
                ir.cancel()
            try:
                if row["request"].get("backend_kind") == "tela":
                    outcome = await tela.cancel(row, self.admin, self.comfy._transport, self._image_requests)
                else:
                    outcome = await cancellation_outcome(row, self._client_for_request)
                row = self.store.update(task_id, **cancellation_fields(row, outcome))
            finally:
                # The caller may disconnect after the stop was committed.
                if row["status"] != "cancelling":
                    self._locks[task_id].notify_all()
                elif not self._stopping and task_id not in self._cancel_monitors:
                    self._cancel_monitors[task_id] = asyncio.create_task(self._monitor_cancel(task_id))
            task_audit.status(self.admin, row)
            return row

    async def _monitor_cancel(self, task_id):
        try:
            while not self._stopping:
                await asyncio.sleep(2)
                try:
                    row = self.get(task_id)
                    if not row or row["status"] != "cancelling":
                        return
                    await self.cancel(task_id, row.get("cancel_reason") or "api_request")
                except TaskStoreError:
                    # Keep the original deadline and the monitor that owns the wake-up.
                    logging.getLogger(__name__).warning("Cannot persist cancellation %s", task_id, exc_info=True)
        finally:
            self._cancel_monitors.pop(task_id, None)

    async def _worker(self, index):
        while True:
            task_id = await self.queue.get()
            try:
                await self._process(task_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self._save_failure(task_id, exc)
            finally:
                self.queue.task_done()

    async def _save_failure(self, task_id, exc, *, background=False):
        """Retry only the status write. Never execute the failed generation again."""
        for delay in (0, 0.05, 0.2, 0.5):
            if delay:
                await asyncio.sleep(delay)
            try:
                await self.fail_from_exception(task_id, exc)
                return True
            except Exception:
                logging.getLogger(__name__).warning("Failed to persist task failure %s", task_id, exc_info=True)
        if not background and not self._stopping:
            pending = asyncio.create_task(self._repair_failure(task_id, exc))
            self._failure_writes.add(pending)
            pending.add_done_callback(self._failure_writes.discard)
        return False

    async def _repair_failure(self, task_id, exc):
        # Retain ownership after extended writer contention without blocking the queue.
        while not self._stopping:
            await asyncio.sleep(5)
            if await self._save_failure(task_id, exc, background=True):
                return

    def _set(self, task_id, **fields):
        return self.store.update_if_active(task_id, **fields)

    async def _begin_run(self, task_id: str) -> dict[str, Any] | None:
        row = self.get(task_id)
        if not row or row["status"] in TERMINAL_STATUSES:
            return None
        if row["status"] == "cancelling":
            await self.cancel(task_id, row.get("cancel_reason") or "api_request")
            async with active_task(self.store, task_id, self._locks[task_id]) as resumed:
                if not resumed:
                    return None
                row = resumed
        return self._set(task_id, status="running", started_at=row.get("started_at") or utc_now())

    async def _process(self, task_id: str) -> None:
        row = await self._begin_run(task_id)
        if not row:
            return
        run = TaskRun(
            task_id=task_id, request=row["request"], settings=self.settings,
            store=self.store, admin=self.admin, changed=self._locks[task_id],
        )
        # An existing prompt already owns its inputs. Poll it even if the source
        # media or the current IR profile is no longer available.
        if not (row.get("comfy_prompt_id") or row.get("upstream_job_id") or row.get("submission_state")):
            if not await prepare_inputs(run):
                return
            runner = run_image_ir if run.request.get("media_type") == "image" else run_context_ir
            if not await prepare_prompt(run, runner, self._ir_tasks):
                return
        if run.is_cancelled():
            return

        group = self._resource_group(run.request)
        if group:
            async with self._resource_locks[group]:
                await self._execute(run, row)
        else:
            await self._execute(run, row)

    def _resource_group(self, request):
        key = request.get("backend_id") or request.get("comfyui_instance_id")
        instance = self.admin.get("comfyui_instances", key) if self.admin and key else None
        if instance and instance.get("resource_group"):
            return ("gpu", instance["resource_group"])
        if request.get("backend_kind") == "tela":
            return ("tela", key)
        return None

    async def _execute(self, run, row):
        if run.is_cancelled():
            return
        if run.request.get("backend_kind") == "tela":
            try:
                await asyncio.wait_for(
                    tela.execute(run, self.comfy._transport, self._image_requests),
                    timeout=self.settings.task_timeout_seconds,
                )
            except asyncio.TimeoutError as exc:
                if (run.current() or {}).get("submission_state") in {"sending", "unknown"}:
                    run.update(submission_state="unknown")
                    raise TaskStateError("提交超时，无法确认 Tela 是否已受理", "UPSTREAM_SUBMISSION_UNKNOWN") from exc
                raise TaskStateError("Tela 生成超时", "TELA_TIMEOUT") from exc
            return
        client = await self._client_for_request(run.request)
        kind = run.request.get("media_type", row["object"])
        chunks = run.request.get("video_chunks")
        if kind == "video" and isinstance(chunks, list) and len(chunks) > 1:
            await generate_chunks(run, client, merge=merge_upscaled_chunks, probe=probe_video_info)
        else:
            assets = (row.get("output") or {}).get("assets", [])
            await generate_assets(run, client, kind, assets, probe=probe_video_info)

    async def fail_from_exception(self, task_id, exc):
        async with active_task(self.store, task_id, self._locks[task_id]) as active:
            if not active:
                return
            saved = self._set(
                task_id, status="failed", stage="finished", completed_at=utc_now(),
                error_code=getattr(exc, "code", "GENERATION_FAILED"), error_message=str(exc)[:4000],
            )
            if saved:
                task_audit.status(self.admin, saved)

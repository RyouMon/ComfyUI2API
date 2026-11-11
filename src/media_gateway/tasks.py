from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from collections.abc import AsyncIterator
from typing import Any

from .comfy import ComfyUIClient, ComfyUIError
from .config import Settings
from .admin_store import AdminStore
from .media import MediaInputError, materialize_request, task_input_path
from .storage import TaskStore, utc_now
from .workflow import WorkflowError, build_graph
from .context_ir import run_context_ir, LLMError


TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


def task_payload(row: dict[str, Any]) -> dict[str, Any]:
    result = {
        "id": row["id"],
        "object": row["object"],
        "model": row["model"],
        "status": row["status"],
        "progress": row["progress"],
        "seconds": row["seconds"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "stage": row["stage"],
        "request_log_id": (row.get("request") or {}).get("request_log_id"),
    }
    if row.get("cancellation"):
        result["cancellation"] = row["cancellation"]
    if row.get("status") == "completed":
        result["video_url"] = f"/v1/videos/{row['id']}/content"
        result["output"] = row.get("output")
    elif row.get("status") == "failed":
        result["error"] = {
            "code": row.get("error_code") or "VIDEO_GENERATION_FAILED",
            "message": row.get("error_message") or "视频生成失败",
        }
    return result


class TaskManager:
    def __init__(self, settings: Settings, store: TaskStore, comfy: ComfyUIClient, admin: AdminStore | None = None):
        self.settings = settings
        self.store = store
        self.admin = admin
        self.comfy = comfy
        self._comfy_clients: dict[tuple[str, str], ComfyUIClient] = {(comfy.base_url, comfy.bearer_token): comfy}
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.creation_lock = asyncio.Lock()
        self._workers: list[asyncio.Task[None]] = []
        self._stopping = False
        self._ir_tasks: dict[str, asyncio.Task] = {}
        self._watch_counts: dict[str, int] = {}
        self._disconnect_tasks: dict[str, asyncio.Task[None]] = {}
        self._remote_cancel_tasks: dict[str, asyncio.Task[dict[str, Any]]] = {}

    async def start(self) -> None:
        self.settings.ensure_directories()
        self.store.open()
        await self.comfy.start()
        recovered = set(self.store.recover_in_progress())
        recovered.update(self.store.queued_ids())
        for task_id in sorted(recovered):
            await self.queue.put(task_id)
        self._stopping = False
        self._workers = [asyncio.create_task(self._worker(index)) for index in range(self.settings.worker_count)]

    async def stop(self) -> None:
        self._stopping = True
        timers = list(self._disconnect_tasks.values())
        self._disconnect_tasks.clear()
        for timer in timers:
            timer.cancel()
        remote_cancels = list(self._remote_cancel_tasks.values())
        for worker in self._workers:
            worker.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        if timers:
            await asyncio.gather(*timers, return_exceptions=True)
        if remote_cancels:
            await asyncio.gather(*remote_cancels, return_exceptions=True)
        for client in list(self._comfy_clients.values()):
            await client.close()
        self._comfy_clients.clear()
        self.store.close()

    async def _client_for_request(self, request: dict[str, Any]) -> ComfyUIClient:
        base_url = str(request.get("comfyui_url") or self.settings.comfyui_base_url).rstrip("/")
        bearer_token = str(request.get("comfyui_token") or "")
        cache_key = (base_url, bearer_token)
        client = self._comfy_clients.get(cache_key)
        if client is None:
            client = ComfyUIClient(
                self.settings,
                base_url=base_url,
                bearer_token=bearer_token,
            )
            await client.start()
            self._comfy_clients[cache_key] = client
        elif client._client is None:
            await client.start()
        return client

    async def create(self, request: dict[str, Any], *, task_id: str | None = None) -> dict[str, Any]:
        task_id = task_id or f"vid_{uuid.uuid4().hex}"
        normalized = await materialize_request(request, self.settings, task_id)
        row = self.store.create(task_id, normalized)
        log_id = normalized.get("request_log_id")
        if self.admin and log_id:
            self.admin.update_request_log(str(log_id), task_id=task_id, status="queued")
        await self.queue.put(task_id)
        return row

    def get(self, task_id: str) -> dict[str, Any] | None:
        return self.store.get(task_id)

    async def cancel(self, task_id: str, reason: str = "api_request") -> dict[str, Any] | None:
        row, changed = self.store.request_cancel(task_id, reason)
        if row is None:
            return None
        if row["status"] != "cancelled":
            return row
        ir_task = self._ir_tasks.get(task_id)
        if ir_task is not None and not ir_task.done():
            ir_task.cancel()
        prompt_id = row.get("comfy_prompt_id")
        cancellation = row.get("cancellation") or {}
        comfy_state = cancellation.get("comfyui") if isinstance(cancellation.get("comfyui"), dict) else {}
        state = comfy_state.get("state") if isinstance(comfy_state, dict) else ""
        needs_remote = changed or state in {"not_submitted", "submission_pending", "cancelling", "error"}
        if prompt_id and needs_remote:
            await self._cancel_remote(task_id, str(prompt_id))
        elif not prompt_id and changed and state != "submission_pending":
            self._set_cancel_state(
                task_id,
                {
                    "state": "not_submitted",
                    "message": "任务尚未提交到 ComfyUI，worker 会在下一阶段检查前停止",
                },
            )
        final = self.get(task_id) or row
        log_id = (final.get("request") or {}).get("request_log_id")
        if self.admin and log_id and final.get("status") == "cancelled":
            self.admin.update_request_log(log_id, status="cancelled", output_json=final.get("cancellation"))
        return final

    def is_cancelled(self, task_id: str) -> bool:
        row = self.store.get(task_id)
        return row is not None and row["status"] == "cancelled"

    async def watch(self, task_id: str, cancel_on_disconnect: bool = False) -> AsyncIterator[dict[str, Any]]:
        self._watch_started(task_id)
        reached_terminal = False
        try:
            while True:
                row = self.store.get(task_id)
                if row is None:
                    return
                yield row
                if row["status"] in TERMINAL_STATUSES:
                    reached_terminal = True
                    return
                await asyncio.sleep(self.settings.event_poll_seconds)
        finally:
            self._watch_stopped(task_id, cancel_on_disconnect and not reached_terminal)

    def _watch_started(self, task_id: str) -> None:
        self._watch_counts[task_id] = self._watch_counts.get(task_id, 0) + 1
        timer = self._disconnect_tasks.pop(task_id, None)
        if timer is not None:
            timer.cancel()

    def _watch_stopped(self, task_id: str, should_cancel: bool) -> None:
        count = max(0, self._watch_counts.get(task_id, 1) - 1)
        if count:
            self._watch_counts[task_id] = count
        else:
            self._watch_counts.pop(task_id, None)
        if should_cancel and not count and not self._stopping:
            self._schedule_disconnect_cancel(task_id)

    def _schedule_disconnect_cancel(self, task_id: str) -> None:
        current = self._disconnect_tasks.get(task_id)
        if current is not None and not current.done():
            return

        async def delayed_cancel() -> None:
            try:
                await asyncio.sleep(self.settings.disconnect_cancel_grace_seconds)
                if self._stopping or self._watch_counts.get(task_id, 0) > 0:
                    return
                row = self.store.get(task_id)
                if row is not None and row["status"] not in TERMINAL_STATUSES:
                    await self.cancel(task_id, "event_stream_disconnected")
            finally:
                if self._disconnect_tasks.get(task_id) is asyncio.current_task():
                    self._disconnect_tasks.pop(task_id, None)

        self._disconnect_tasks[task_id] = asyncio.create_task(delayed_cancel())

    async def _worker(self, index: int) -> None:
        while True:
            task_id = await self.queue.get()
            try:
                await self._process(task_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # the task record is updated in _process
                await self.fail_from_exception(task_id, exc)
            finally:
                self.queue.task_done()

    async def _process(self, task_id: str) -> None:
        row = self.store.get(task_id)
        if row is None or row["status"] in TERMINAL_STATUSES:
            return
        request = row["request"]
        task_dir = self.settings.task_dir(task_id)
        if request.get("context_ir_enabled") and not request.get("context_ir_completed") and not row.get("comfy_prompt_id"):
            if self.admin is None:
                raise LLMError("Context IR 管理配置不可用", "IR_CONFIG_MISSING")
            profile = self.admin.get_with_secrets("video_models", str(request["model"]))
            if not profile or not profile.get("enabled"):
                raise LLMError("视频模型已停用", "IR_CONFIG_MISSING")
            if self.store.update_if_active(task_id, status="in_progress", stage="understanding_media", progress=1, started_at=row.get("started_at") or utc_now()) is None:
                return
            log_id = request.get("request_log_id")

            async def progress(report: dict[str, Any]) -> None:
                stage = "writing_prompt" if report.get("status") == "complete" else "understanding_media"
                value = 3 if stage == "writing_prompt" else 2
                self.store.update_if_active(task_id, stage=stage, progress=value)
                if log_id and self.admin and not self.is_cancelled(task_id):
                    self.admin.update_request_log(log_id, status=stage, ir_json={"media_understanding": report})

            ir_task = asyncio.create_task(
                run_context_ir(
                    settings=self.settings,
                    admin=self.admin,
                    model=profile,
                    normalized=request,
                    task_dir=task_dir,
                    progress=progress,
                )
            )
            self._ir_tasks[task_id] = ir_task
            try:
                request, ir_payload = await ir_task
            except asyncio.CancelledError:
                if self.is_cancelled(task_id):
                    return
                raise
            finally:
                self._ir_tasks.pop(task_id, None)
            if self.is_cancelled(task_id):
                return
            safe_request_json = json.dumps(request, ensure_ascii=False, separators=(",", ":"))
            if self.store.update_if_active(task_id, prompt=str(request["prompt"]), request_json=safe_request_json) is None:
                return
            if log_id and self.admin:
                safe = {k: v for k, v in request.items() if k not in {"comfyui_token", "workflows"}}
                self.admin.update_request_log(log_id, ir_json=ir_payload, normalized_json=safe, status="submitting")
            (task_dir / "context_ir.json").write_text(json.dumps(ir_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        comfy = await self._client_for_request(request)
        remote_prompt_id = row.get("comfy_prompt_id")
        if remote_prompt_id:
            updated = self.store.update_if_active(
                task_id,
                status="in_progress",
                progress=max(int(row["progress"]), 20),
                stage="polling",
                started_at=row.get("started_at") or utc_now(),
            )
            if updated is None:
                return
            prompt_id = str(remote_prompt_id)
        else:
            updated = self.store.update_if_active(
                task_id,
                status="in_progress",
                progress=5,
                stage="uploading",
                started_at=row.get("started_at") or utc_now(),
            )
            if updated is None:
                return
            uploaded_media: dict[str, list[dict[str, str]]] = {"images": [], "videos": [], "audios": []}
            upload_subfolder = f"media-gateway/{task_id}"
            for field in ("images", "videos", "audios"):
                entries = request.get(field) or []
                for entry in entries:
                    if self.is_cancelled(task_id):
                        return
                    source = task_input_path(task_dir, entry)
                    uploaded = await comfy.upload(source, upload_subfolder)
                    if self.is_cancelled(task_id):
                        return
                    uploaded_media[field].append(uploaded)
                    progress = min(18, 5 + sum(len(uploaded_media[name]) for name in uploaded_media) * 2)
                    self.store.update_if_active(task_id, progress=progress, stage="uploading")
            if self.is_cancelled(task_id):
                return
            if self.store.update_if_active(task_id, progress=19, stage="building_workflow") is None:
                return
            graph, metadata = build_graph(
                Path(str(request.get("workflow_template_path") or self.settings.workflow_template_path)),
                request=request,
                uploaded_media=uploaded_media,
                task_id=task_id,
                api_json=request.get("workflow_api_json"),
                input_bindings=request.get("workflow_input_bindings"),
            )
            (task_dir / "workflow.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
            (task_dir / "workflow_metadata.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            if self.is_cancelled(task_id):
                return
            if self.store.update_if_active(task_id, progress=20, stage="submitting") is None:
                return
            submission_id = str(uuid.uuid4())
            submission = {"address": comfy.base_url, "path": "/prompt", "requested_prompt_id": submission_id,
                          "submitted_at": utc_now(), "status": "submitting"}
            submission_path = task_dir / "submission.json"
            submission_path.write_text(json.dumps(submission, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                prompt_id = await comfy.submit(graph, submission_id)
            except Exception as exc:
                submission.update(status="failed", error=str(exc), finished_at=utc_now())
                submission_path.write_text(json.dumps(submission, ensure_ascii=False, indent=2), encoding="utf-8")
                raise
            submission.update(status="accepted", prompt_id=prompt_id, finished_at=utc_now())
            submission_path.write_text(json.dumps(submission, ensure_ascii=False, indent=2), encoding="utf-8")
            if self.is_cancelled(task_id):
                await self._cancel_remote(task_id, prompt_id)
                return
            if self.store.update_if_active(
                task_id,
                comfy_prompt_id=prompt_id,
                status="in_progress",
                progress=22,
                stage="polling",
            ) is None:
                await self._cancel_remote(task_id, prompt_id)
                return
        outputs = await comfy.wait_for_video(
            prompt_id,
            progress_callback=lambda value: self._progress(task_id, value),
            output_node_id=str(request.get("output_node_id") or self.settings.output_node_id),
            should_stop=lambda: self.is_cancelled(task_id),
        )
        if self.is_cancelled(task_id):
            return
        if not outputs:
            raise ComfyUIError("ComfyUI 没有返回视频文件", "COMFYUI_NO_OUTPUT")
        output_path = self.settings.video_path(task_id)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        first = outputs[0]
        output_path.write_bytes(first.data)
        output_json = {
            "videos": [
                {
                    "filename": item.filename,
                    "subfolder": item.subfolder,
                    "mime_type": item.mime_type,
                    "primary": index == 0,
                }
                for index, item in enumerate(outputs)
            ]
        }
        self.store.update_if_active(
            task_id,
            status="completed",
            progress=100,
            stage="completed",
            completed_at=utc_now(),
            video_path=str(output_path),
            output_json=json.dumps(output_json, ensure_ascii=False, separators=(",", ":")),
        )
        log_id = request.get("request_log_id")
        if self.admin and log_id:
            self.admin.update_request_log(log_id, status="completed", output_json=output_json)

    async def _progress(self, task_id: str, value: int) -> None:
        row = self.store.get(task_id)
        if row is not None and row["status"] == "in_progress":
            self.store.update_if_active(task_id, progress=max(int(row["progress"]), min(99, int(value))))

    async def _cancel_remote(self, task_id: str, prompt_id: str) -> dict[str, Any]:
        existing = self._remote_cancel_tasks.get(task_id)
        if existing is not None and not existing.done():
            return await existing
        task = asyncio.create_task(self._perform_remote_cancel(task_id, prompt_id))
        self._remote_cancel_tasks[task_id] = task
        try:
            return await task
        finally:
            if self._remote_cancel_tasks.get(task_id) is task:
                self._remote_cancel_tasks.pop(task_id, None)

    async def _perform_remote_cancel(self, task_id: str, prompt_id: str) -> dict[str, Any]:
        try:
            row = self.store.get(task_id)
            request = row.get("request") if row else {}
            comfy = await self._client_for_request(request or {})
            delivered = await comfy.cancel_job(prompt_id)
        except ComfyUIError as exc:
            state = {
                "state": "error",
                "prompt_id": prompt_id,
                "code": exc.code,
                "message": str(exc)[:2000],
            }
        except Exception as exc:
            state = {
                "state": "error",
                "prompt_id": prompt_id,
                "code": "CANCEL_ERROR",
                "message": str(exc)[:2000],
            }
        else:
            state = {
                "state": "dispatched" if delivered else "noop",
                "prompt_id": prompt_id,
                "delivered": delivered,
            }
        self._set_cancel_state(task_id, state)
        return state

    def _set_cancel_state(self, task_id: str, state: dict[str, Any]) -> None:
        row = self.store.get(task_id)
        if row is None:
            return
        cancellation = dict(row.get("cancellation") or {})
        cancellation["requested_at"] = cancellation.get("requested_at") or utc_now()
        cancellation["reason"] = cancellation.get("reason") or "api_request"
        cancellation["comfyui"] = state
        try:
            self.store.update(
                task_id,
                cancel_json=json.dumps(cancellation, ensure_ascii=False, separators=(",", ":")),
            )
        except KeyError:
            return

    async def _mark_failed(self, task_id: str, code: str, message: str) -> None:
        row = self.store.get(task_id)
        if row is None or row["status"] in {"completed", "cancelled"}:
            return
        self.store.update_if_active(
            task_id,
            status="failed",
            progress=100,
            stage="failed",
            completed_at=utc_now(),
            error_code=code,
            error_message=message[:4000],
        )
        log_id = (row.get("request") or {}).get("request_log_id")
        if self.admin and log_id:
            self.admin.update_request_log(log_id, status="failed", error_message=message[:4000])

    async def fail_from_exception(self, task_id: str, exc: Exception) -> None:
        if isinstance(exc, (ComfyUIError, WorkflowError, MediaInputError, LLMError)):
            await self._mark_failed(task_id, getattr(exc, "code", "INPUT_ERROR"), str(exc))
        else:
            await self._mark_failed(task_id, "WORKER_ERROR", str(exc))


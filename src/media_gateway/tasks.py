from __future__ import annotations
import asyncio
import copy
import json
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any
from .aspect_ratio import resolve_auto_ratio_from_media
from .comfy import ComfyUIClient, ComfyUIError
from .config import Settings
from .admin_store import AdminStore
from .audit import safe_json
from .media import MediaInputError, externalize_inline_media, materialize_request, task_input_path
from .video_preprocess import merge_upscaled_chunks, prepare_video_inputs, probe_video_info
from .storage import TaskStore, utc_now
from .workflow import WorkflowError, build_graph, order_custom_combo_inputs
from .images import build_image_graph
from .image_output import prepare_image_output
from .context_ir import run_context_ir, LLMError
from .image_ir import run_image_ir

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
_DEFINITIVE_COMFY_FAILURES = {
    "COMFYUI_JOB_FAILED",
    "COMFYUI_VALIDATION",
    "COMFYUI_HTTP",
    "COMFYUI_AUTH",
    "COMFYUI_NO_OUTPUT",
    "OUTPUT_DIMENSION_MISMATCH",
    "OUTPUT_COUNT_MISMATCH",
}


class TaskStateError(RuntimeError):
    def __init__(self, message: str, code: str = "TASK_STATE_CONFLICT"):
        super().__init__(message)
        self.code = code


def _original_prompt_of(request: dict[str, Any]) -> str:
    if isinstance(request.get("original_prompt"), str) and request["original_prompt"].strip():
        return request["original_prompt"].strip()
    original = request.get("original_request")
    if isinstance(original, dict):
        if isinstance(original.get("prompt"), str) and original["prompt"].strip():
            return original["prompt"].strip()
        for item in original.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str) and item["text"].strip():
                return item["text"].strip()
    return str(request.get("prompt") or "").strip()


def reported_progress(row: dict[str, Any]) -> int | None:
    """Expose a percentage only after a measured value or terminal result exists."""
    value = row.get("progress")
    if value is None:
        return None
    if row.get("status") not in TERMINAL_STATUSES and int(value) <= 0:
        return None
    return int(value)

def task_payload(row: dict[str, Any]) -> dict[str, Any]:
    result = {
        "id": row["id"],
        "object": row["object"],
        "model": row["model"],
        "status": row["status"],
        "progress": reported_progress(row),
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
        self.settings, self.store, self.comfy, self.admin = settings, store, comfy, admin
        self._comfy_clients = {(comfy.base_url, comfy.bearer_token, comfy.auth_mode, comfy.auth_username, comfy.proxy_url, comfy.tls_verify): comfy}
        self.queue = asyncio.Queue()
        self.creation_lock = asyncio.Lock()
        self._locks = defaultdict(asyncio.Lock)
        self._workers = []
        self._ir_tasks = {}
        self._cancel_monitors = {}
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
        background = [*self._workers, *self._cancel_monitors.values()]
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
        row = self.store.create(task_id, request)
        if self.admin and request.get("request_log_id"):
            log_fields = {"task_id": task_id, "status": "queued", "normalized_json": safe_json(request)}
            if request.get("original_request") is not None:
                log_fields["input_json"] = safe_json(request["original_request"])
            self.admin.update_request_log(request["request_log_id"], **log_fields)
        await self.queue.put(task_id)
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

    def _log_status(self, row):
        log_id = row["request"].get("request_log_id")
        if self.admin and log_id:
            self.admin.update_request_log(log_id, status=row["status"], error_message=row.get("error_message"), output_json=row.get("output"))

    def _refresh_instance_connection(self, request: dict[str, Any]) -> None:
        instance_id = request.get("comfyui_instance_id")
        if not instance_id or not self.admin:
            return
        instance = self.admin.get_with_secrets("comfyui_instances", str(instance_id))
        if not instance:
            return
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
            self._refresh_instance_connection(request)
            request["refresh_media_understanding"] = bool(refresh_media_understanding)
            if refresh_media_understanding:
                request["context_ir_completed"] = False
                request["prompt"] = _original_prompt_of(request)
                if isinstance(request.get("video_chunks"), list):
                    for chunk in request["video_chunks"]:
                        if isinstance(chunk, dict):
                            chunk["output_path"] = None
                if (
                    request.get("requested_ratio") == "auto"
                    and (request.get("auto_ratio_source") or {}).get("kind") == "context_ir"
                ):
                    request["ratio_resolved"] = False
                    request["ratio"] = "auto"
                next_comfy_prompt_id = None
                request.pop("verify_comfy_prompt_id", None)
            else:
                existing_pid = row.get("comfy_prompt_id")
                if existing_pid and row.get("error_code") not in _DEFINITIVE_COMFY_FAILURES:
                    next_comfy_prompt_id = existing_pid
                    request["verify_comfy_prompt_id"] = True
                else:
                    next_comfy_prompt_id = None
                    request.pop("verify_comfy_prompt_id", None)
            request["retry_count"] = int(request.get("retry_count") or 0) + 1
            request["retried_at"] = utc_now()
            kind = request.get("media_type", row["object"])
            video_chunks = request.get("video_chunks") if kind == "video" and isinstance(request.get("video_chunks"), list) else None
            if video_chunks:
                done_chunks = sum(1 for item in video_chunks if isinstance(item, dict) and item.get("output_path"))
                progress = int(done_chunks / max(1, len(video_chunks)) * 95) if done_chunks else 0
            else:
                count = request.get("n", 1) if kind == "image" else 1
                assets = (row.get("output") or {}).get("assets", [])
                progress = int(len(assets) / max(1, count) * 100) if assets else 0
            updated = self.store.retry_failed(
                task_id,
                request=request,
                comfy_prompt_id=next_comfy_prompt_id,
                progress=progress,
            )
            if updated is None:
                raise TaskStateError("任务状态已变化，无法重试", "TASK_NOT_RETRYABLE")
            log_id = request.get("request_log_id")
            if self.admin and log_id:
                self.admin.update_request_log(
                    log_id,
                    status="queued",
                    error_message=None,
                    normalized_json=safe_json(request),
                )
            await self.queue.put(task_id)
            return updated

    async def cancel(self, task_id, reason="api_request"):
        async with self._locks[task_id]:
            row, changed = self.store.request_cancel(task_id, reason)
            if not row or row["status"] in TERMINAL_STATUSES:
                return row
            ir = self._ir_tasks.get(task_id)
            if ir and not ir.done():
                ir.cancel()
            pid = row.get("comfy_prompt_id")
            cancellation = row.get("cancellation") or {}
            if not pid:
                cancellation["comfyui"] = {"state": "not_submitted"}
                row = self.store.update(task_id, status="cancelled", stage="finished", completed_at=utc_now(), cancel_json=json.dumps(cancellation))
            else:
                client = await self._client_for_request(row["request"])
                try:
                    delivered = await client.cancel_job(pid)
                    confirmed = False
                    completed = False
                    for _ in range(20):
                        history = await client.history(pid)
                        status = history.get("status", {})
                        if status.get("completed") and status.get("status_str") in {"success", "completed"}:
                            completed = True
                            break
                        queue = (await client._request("GET", "/queue")).json()
                        if not isinstance(queue, dict) or not all(k in queue for k in ("queue_running", "queue_pending")):
                            raise ComfyUIError("无法核实任务是否已停止", "CANCEL_UNCONFIRMED")
                        ids = {str(x[1]) for name in ("queue_running", "queue_pending") for x in queue[name] if isinstance(x, list) and len(x) > 1}
                        if pid not in ids and (delivered or history):
                            confirmed = True
                            break
                        await asyncio.sleep(.5)
                    cancellation["comfyui"] = {"state": "completed_before_cancel" if completed else "confirmed" if confirmed else "pending", "prompt_id": pid}
                    if completed:
                        row = self.store.update(task_id, status="running", cancel_json=json.dumps(cancellation))
                    elif confirmed:
                        row = self.store.update(task_id, status="cancelled", stage="finished", completed_at=utc_now(), cancel_json=json.dumps(cancellation))
                    else:
                        row = self.store.update(task_id, cancel_json=json.dumps(cancellation))
                except Exception as exc:
                    cancellation["comfyui"] = {"state": "error", "code": getattr(exc, "code", "CANCEL_FAILED"), "message": str(exc), "prompt_id": pid}
                    row = self.store.update(task_id, status="running", cancel_json=json.dumps(cancellation))
            self._log_status(row)
            if row["status"] == "cancelling" and task_id not in self._cancel_monitors:
                self._cancel_monitors[task_id] = asyncio.create_task(self._monitor_cancel(task_id))
            return row

    async def _monitor_cancel(self, task_id):
        try:
            while not self._stopping:
                await asyncio.sleep(2)
                row = self.get(task_id)
                if not row or row["status"] != "cancelling":
                    return
                await self.cancel(task_id, row.get("cancel_reason") or "api_request")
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
                await self.fail_from_exception(task_id, exc)
            finally:
                self.queue.task_done()

    def _set(self, task_id, **fields):
        return self.store.update_if_active(task_id, **fields)

    async def _process(self, task_id):
        row = self.get(task_id)
        if not row or row["status"] in TERMINAL_STATUSES:
            return
        if row["status"] == "cancelling":
            row = await self.cancel(task_id, row.get("cancel_reason") or "api_request")
            if row["status"] != "running":
                return
        request = row["request"]
        folder = self.settings.task_dir(task_id)
        if not self._set(task_id, status="running", started_at=row.get("started_at") or utc_now()):
            return
        if not request.get("inputs_prepared") and not row.get("comfy_prompt_id"):
            if not self._set(task_id, status="running", stage="preparing_inputs"):
                return
            request = await materialize_request(
                request,
                self.settings,
                task_id,
                store=self.store,
                chat_admin=self.admin,
            )
            request = await prepare_video_inputs(request, folder)
            request["inputs_prepared"] = True
            request = await resolve_auto_ratio_from_media(request, folder)
            if not self._set(task_id, request_json=json.dumps(request, ensure_ascii=False)):
                return
            if self.admin and request.get("request_log_id"):
                self.admin.update_request_log(request["request_log_id"], normalized_json=safe_json(request))
        elif request.get("inputs_prepared") and request.get("requested_ratio") == "auto" and not request.get("ratio_resolved") and not row.get("comfy_prompt_id"):
            request = await resolve_auto_ratio_from_media(request, folder)
            if not self._set(task_id, request_json=json.dumps(request, ensure_ascii=False)):
                return
            if self.admin and request.get("request_log_id"):
                self.admin.update_request_log(request["request_log_id"], normalized_json=safe_json(request))
        if request.get("context_ir_enabled") and not request.get("context_ir_completed") and not row.get("comfy_prompt_id"):
            profile = request.get("ir_model_snapshot") or (self.admin.get_with_secrets("video_models", request.get("base_model_id", request["model"])) if self.admin else None)
            if profile and request.get("ir_provider_id"):
                profile = {**profile, "ir_provider_id": request["ir_provider_id"]}
            if not profile:
                raise LLMError("模型配置不存在", "IR_CONFIG_MISSING")
            self._set(task_id, stage="understanding_media")
            async def progress(report):
                stage = "writing_prompt" if report.get("status") == "complete" else "understanding_media"
                self._set(task_id, stage=stage)
            runner = run_image_ir if request.get("media_type") == "image" else run_context_ir
            ir = asyncio.create_task(runner(settings=self.settings, admin=self.admin, model=profile, normalized=request, task_dir=folder, progress=progress))
            self._ir_tasks[task_id] = ir
            try:
                request, ir_result = await ir
            except asyncio.CancelledError:
                if self.is_cancelled(task_id):
                    return
                raise
            finally:
                self._ir_tasks.pop(task_id, None)
            (folder / "context_ir.json").write_text(json.dumps(ir_result, ensure_ascii=False, indent=2), encoding="utf-8")
            if not self._set(task_id, prompt=request["prompt"], request_json=json.dumps(request, ensure_ascii=False)):
                return
            if self.admin and request.get("request_log_id"):
                self.admin.update_request_log(
                    request["request_log_id"],
                    ir_json=ir_result,
                    normalized_json=safe_json(request),
                )
        if self.is_cancelled(task_id):
            return
        client = await self._client_for_request(request)
        kind = request.get("media_type", row["object"])
        if kind == "video" and isinstance(request.get("video_chunks"), list) and len(request["video_chunks"]) > 1:
            await self._process_chunked_video(task_id, request, folder, client)
            return
        count = request.get("n", 1) if kind == "image" else 1
        assets = (row.get("output") or {}).get("assets", [])
        uploaded = None
        for iteration in range(len(assets), count):
            current = self.get(task_id)
            if not current or current["status"] in TERMINAL_STATUSES:
                return
            pid = current.get("comfy_prompt_id")
            if pid and request.get("verify_comfy_prompt_id"):
                self._set(task_id, stage="waiting_for_backend")
                history = await client.history(pid)
                if history:
                    history_status = history.get("status") if isinstance(history.get("status"), dict) else {}
                    if str(history_status.get("status_str") or "").lower() in {"error", "failed", "failure"}:
                        pid = None
                else:
                    queue = await client.queue_status()
                    active_ids = {
                        str(item[1])
                        for name in ("queue_running", "queue_pending")
                        for item in queue.get(name, [])
                        if isinstance(item, list) and len(item) > 1
                    }
                    if pid not in active_ids:
                        pid = None
                request.pop("verify_comfy_prompt_id", None)
                if not self._set(task_id, comfy_prompt_id=pid, request_json=json.dumps(request, ensure_ascii=False)):
                    return
            submission_unknown = False
            if not pid:
                if uploaded is None:
                    uploaded = {"images": [], "videos": [], "audios": []}
                    self._set(task_id, stage="preparing_inputs")
                    for field in uploaded:
                        for item in request.get(field) or []:
                            if self.is_cancelled(task_id):
                                return
                            uploaded[field].append(await client.upload(task_input_path(folder, item), f"comfyui2api/{task_id}"))
                self._set(task_id, stage="preparing_workflow")
                if kind == "image":
                    graph, meta = build_image_graph(request, uploaded, task_id, iteration)
                else:
                    graph, meta = build_graph(Path(str(request.get("workflow_template_path") or self.settings.workflow_template_path)), request=request, uploaded_media=uploaded, task_id=task_id, api_json=request.get("workflow_api_json"), input_bindings=request.get("workflow_input_bindings"))
                order_custom_combo_inputs(graph)
                (folder / "workflow.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
                (folder / "workflow_metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                async with self._locks[task_id]:
                    if self.is_cancelled(task_id):
                        return
                    pid = str(uuid.uuid4())
                    # Persist the requested upstream ID BEFORE sending. Uncertain network
                    # acceptance resumes polling this ID and never submits another job.
                    self._set(task_id, comfy_prompt_id=pid, status="running", stage="waiting_for_backend")
                    submission = {"requested_prompt_id": pid, "submitted_at": utc_now(), "status": "submitting", "iteration": iteration + 1}
                    path = folder / "submission.json"
                    path.write_text(json.dumps(submission, ensure_ascii=False), encoding="utf-8")
                    try:
                        actual = await client.submit(graph, pid)
                    except ComfyUIError as exc:
                        if exc.code not in {"COMFYUI_TIMEOUT", "COMFYUI_UNAVAILABLE"}:
                            raise
                        submission_unknown = True
                        self._set(task_id, stage="submission_unknown")
                        submission.update(status="submission_unknown", error=str(exc))
                    else:
                        pid = actual
                        self._set(task_id, comfy_prompt_id=pid, stage="generating")
                        submission.update(status="accepted", prompt_id=pid)
                    path.write_text(json.dumps(submission, ensure_ascii=False, indent=2), encoding="utf-8")
            if submission_unknown:
                # Verify whether ComfyUI actually accepted the prompt instead of polling forever
                # when a connection drop prevented /prompt from reaching ComfyUI.
                history = await client.history(pid)
                if not history:
                    queue = await client.queue_status()
                    active_ids = {
                        str(item[1])
                        for name in ("queue_running", "queue_pending")
                        for item in queue.get(name, [])
                        if isinstance(item, list) and len(item) > 1
                    }
                    if pid not in active_ids:
                        raise ComfyUIError("无法确认 ComfyUI 已接收任务，请恢复连接后重试生成", "COMFYUI_UNAVAILABLE")
            progress_base = len(assets)

            async def comfy_progress(value: int):
                current = self.get(task_id)
                if not current or current["status"] in TERMINAL_STATUSES:
                    return
                # ComfyUI reports progress for one execution. Map that slice
                # onto the whole task when an image request asks for n items.
                upstream = max(0, min(99, int(value)))
                overall = int(((progress_base + upstream / 100) / max(1, count)) * 100)
                previous = int(current.get("progress") or 0)
                self._set(
                    task_id,
                    progress=min(99, max(previous, overall)),
                    stage="generating",
                )

            outputs = await client.wait_for_video(
                pid,
                progress_callback=comfy_progress,
                output_node_id=str(request["output_node_id"]),
                media_type=kind,
                should_stop=lambda: (self.get(task_id) or {}).get("status") == "cancelled",
            )
            async with self._locks[task_id]:
                row = self.get(task_id)
                if not row or row["status"] == "cancelled":
                    return
                if not outputs:
                    raise ComfyUIError("指定节点未返回产物", "COMFYUI_NO_OUTPUT")
                if kind == "image" and len(outputs) != 1:
                    raise ComfyUIError("工作流每次应返回一张主图片；请将批次绑定到 n", "OUTPUT_COUNT_MISMATCH")
                self._set(task_id, stage="saving_outputs")
                for output in outputs[:1]:
                    out_id = f"output-{len(assets) + 1}"
                    info = {"id": out_id, "type": kind, "role": "primary", "seed": (request["seed"] + iteration) % (2**53)}
                    data = output.data
                    if kind == "image":
                        fmt = request.get("output_format", "png")
                        data = prepare_image_output(data, fmt, (request["width"], request["height"]))
                        info.update(width=request["width"], height=request["height"])
                        ext, mime = "." + fmt, "image/" + fmt
                    else:
                        ext, mime = Path(output.filename).suffix or ".mp4", output.mime_type
                        info.update(width=request["width"], height=request["height"], duration=request["seconds"])
                    path = folder / "outputs" / (out_id + ext)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temp = path.with_suffix(path.suffix + ".tmp")
                    temp.write_bytes(data)
                    temp.replace(path)
                    if kind == "video":
                        probed_out = await probe_video_info(path)
                        if isinstance(probed_out, dict):
                            if isinstance(probed_out.get("width"), int) and probed_out["width"] > 0:
                                info["width"] = probed_out["width"]
                            if isinstance(probed_out.get("height"), int) and probed_out["height"] > 0:
                                info["height"] = probed_out["height"]
                            if isinstance(probed_out.get("duration"), (int, float)) and probed_out["duration"] > 0:
                                info["duration"] = round(float(probed_out["duration"]), 3)
                        elif request.get("input_video_duration"):
                            info["duration"] = request["input_video_duration"]
                    info.update(path=path.relative_to(folder).as_posix(), url=f"/v1/tasks/{task_id}/outputs/{out_id}", mime_type=mime, filename=task_id + "-" + out_id + ext, size_bytes=len(data))
                    assets.append(info)
                fields = {"output_json": json.dumps({"assets": assets}, ensure_ascii=False), "comfy_prompt_id": pid if len(assets) == count else None}
                if kind == "video":
                    # Store only a data-directory-relative path in SQLite.
                    fields["video_path"] = (Path("tasks") / task_id / assets[0]["path"]).as_posix()
                if len(assets) == count:
                    fields.update(status="completed", stage="finished", progress=100, completed_at=utc_now())
                else:
                    fields.update(progress=int(len(assets) / count * 100))
                saved = self._set(task_id, **fields)
                if saved:
                    self._log_status(saved)

    async def _process_chunked_video(
        self,
        task_id: str,
        request: dict[str, Any],
        folder: Path,
        client: ComfyUIClient,
    ) -> None:
        chunks = request["video_chunks"]
        total_chunks = len(chunks)
        for chunk_idx, chunk in enumerate(chunks):
            existing_out = chunk.get("output_path")
            if existing_out and (folder / existing_out).is_file():
                continue
            current = self.get(task_id)
            if not current or current["status"] in TERMINAL_STATUSES:
                return
            pid = current.get("comfy_prompt_id")
            if pid and request.get("verify_comfy_prompt_id"):
                self._set(task_id, stage="waiting_for_backend")
                history = await client.history(pid)
                if history:
                    history_status = history.get("status") if isinstance(history.get("status"), dict) else {}
                    if str(history_status.get("status_str") or "").lower() in {"error", "failed", "failure"}:
                        pid = None
                else:
                    queue = await client.queue_status()
                    active_ids = {
                        str(item[1])
                        for name in ("queue_running", "queue_pending")
                        for item in queue.get(name, [])
                        if isinstance(item, list) and len(item) > 1
                    }
                    if pid not in active_ids:
                        pid = None
                request.pop("verify_comfy_prompt_id", None)
                if not self._set(task_id, comfy_prompt_id=pid, request_json=json.dumps(request, ensure_ascii=False)):
                    return

            submission_unknown = False
            if not pid:
                if self.is_cancelled(task_id):
                    return
                self._set(task_id, stage="preparing_inputs")
                chunk_input = folder / str(chunk["input_path"])
                uploaded_video = await client.upload(chunk_input, f"comfyui2api/{task_id}/chunk-{chunk_idx + 1:02d}")
                uploaded = {"images": [], "videos": [uploaded_video], "audios": []}
                self._set(task_id, stage="preparing_workflow")
                graph, meta = build_graph(
                    Path(str(request.get("workflow_template_path") or self.settings.workflow_template_path)),
                    request=request,
                    uploaded_media=uploaded,
                    task_id=f"{task_id}_chunk_{chunk_idx + 1:02d}",
                    api_json=request.get("workflow_api_json"),
                    input_bindings=request.get("workflow_input_bindings"),
                )
                order_custom_combo_inputs(graph)
                meta["chunking"] = {
                    "enabled": True,
                    "total_chunks": total_chunks,
                    "current_chunk": chunk_idx + 1,
                }
                (folder / "workflow.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
                (folder / "workflow_metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                async with self._locks[task_id]:
                    if self.is_cancelled(task_id):
                        return
                    pid = str(uuid.uuid4())
                    self._set(task_id, comfy_prompt_id=pid, status="running", stage="waiting_for_backend")
                    submission = {
                        "requested_prompt_id": pid,
                        "submitted_at": utc_now(),
                        "status": "submitting",
                        "chunk_index": chunk_idx + 1,
                        "total_chunks": total_chunks,
                    }
                    sub_path = folder / "submission.json"
                    sub_path.write_text(json.dumps(submission, ensure_ascii=False), encoding="utf-8")
                    try:
                        actual = await client.submit(graph, pid)
                    except ComfyUIError as exc:
                        if exc.code not in {"COMFYUI_TIMEOUT", "COMFYUI_UNAVAILABLE"}:
                            raise
                        submission_unknown = True
                        self._set(task_id, stage="submission_unknown")
                        submission.update(status="submission_unknown", error=str(exc))
                    else:
                        pid = actual
                        self._set(task_id, comfy_prompt_id=pid, stage="generating")
                        submission.update(status="accepted", prompt_id=pid)
                    sub_path.write_text(json.dumps(submission, ensure_ascii=False, indent=2), encoding="utf-8")

            if submission_unknown:
                history = await client.history(pid)
                if not history:
                    queue = await client.queue_status()
                    active_ids = {
                        str(item[1])
                        for name in ("queue_running", "queue_pending")
                        for item in queue.get(name, [])
                        if isinstance(item, list) and len(item) > 1
                    }
                    if pid not in active_ids:
                        raise ComfyUIError("无法确认 ComfyUI 已接收分片任务，请恢复连接后重试生成", "COMFYUI_UNAVAILABLE")

            done_before = sum(1 for item in chunks if item.get("output_path") and (folder / item["output_path"]).is_file())

            async def comfy_progress(value: int, base: int = done_before):
                current_row = self.get(task_id)
                if not current_row or current_row["status"] in TERMINAL_STATUSES:
                    return
                upstream = max(0, min(99, int(value)))
                overall = int(((base + upstream / 100.0) / max(1, total_chunks)) * 95)
                previous = int(current_row.get("progress") or 0)
                self._set(task_id, progress=min(95, max(previous, overall)), stage="generating")

            outputs = await client.wait_for_video(
                pid,
                progress_callback=comfy_progress,
                output_node_id=str(request["output_node_id"]),
                media_type="video",
                should_stop=lambda: (self.get(task_id) or {}).get("status") == "cancelled",
            )
            async with self._locks[task_id]:
                row = self.get(task_id)
                if not row or row["status"] == "cancelled":
                    return
                if not outputs:
                    raise ComfyUIError(f"第 {chunk_idx + 1}/{total_chunks} 段超分未返回视频产物", "COMFYUI_NO_OUTPUT")
                output = outputs[0]
                ext = Path(output.filename).suffix or ".mp4"
                chunk_out_path = folder / "chunks" / f"chunk-{chunk_idx + 1:02d}-2k{ext}"
                chunk_out_path.parent.mkdir(parents=True, exist_ok=True)
                temp = chunk_out_path.with_suffix(chunk_out_path.suffix + ".tmp")
                temp.write_bytes(output.data)
                temp.replace(chunk_out_path)
                chunk["output_path"] = chunk_out_path.relative_to(folder).as_posix()
                done_now = sum(1 for item in chunks if item.get("output_path") and (folder / item["output_path"]).is_file())
                next_progress = min(95, int(done_now / max(1, total_chunks) * 95))
                if not self._set(
                    task_id,
                    comfy_prompt_id=None,
                    progress=next_progress,
                    request_json=json.dumps(request, ensure_ascii=False),
                ):
                    return
                if self.admin and request.get("request_log_id"):
                    self.admin.update_request_log(request["request_log_id"], normalized_json=safe_json(request))

        if self.is_cancelled(task_id):
            return
        self._set(task_id, stage="saving_outputs", progress=96)
        chunk_paths = [folder / str(item["output_path"]) for item in chunks]
        source_rel = request.get("video_chunk_source_path")
        original_source = (folder / str(source_rel)) if source_rel else None
        has_audio = bool((request.get("input_video_meta") or {}).get("has_audio"))
        out_id = "output-1"
        final_path = folder / "outputs" / f"{out_id}.mp4"
        await merge_upscaled_chunks(
            chunk_paths,
            chunks,
            original_source=original_source,
            destination=final_path,
            has_audio=has_audio,
        )
        probed_out = await probe_video_info(final_path)
        info: dict[str, Any] = {
            "id": out_id,
            "type": "video",
            "role": "primary",
            "seed": request["seed"],
            "width": request["width"],
            "height": request["height"],
            "duration": request.get("input_video_duration") or request["seconds"],
        }
        if isinstance(probed_out, dict):
            if isinstance(probed_out.get("width"), int) and probed_out["width"] > 0:
                info["width"] = probed_out["width"]
            if isinstance(probed_out.get("height"), int) and probed_out["height"] > 0:
                info["height"] = probed_out["height"]
            if isinstance(probed_out.get("duration"), (int, float)) and probed_out["duration"] > 0:
                info["duration"] = round(float(probed_out["duration"]), 3)
        info.update(
            path=final_path.relative_to(folder).as_posix(),
            url=f"/v1/tasks/{task_id}/outputs/{out_id}",
            mime_type="video/mp4",
            filename=f"{task_id}-{out_id}.mp4",
            size_bytes=final_path.stat().st_size,
        )
        async with self._locks[task_id]:
            row = self.get(task_id)
            if not row or row["status"] == "cancelled":
                return
            saved = self._set(
                task_id,
                output_json=json.dumps({"assets": [info]}, ensure_ascii=False),
                video_path=(Path("tasks") / task_id / info["path"]).as_posix(),
                comfy_prompt_id=None,
                status="completed",
                stage="finished",
                progress=100,
                completed_at=utc_now(),
            )
            if saved:
                self._log_status(saved)

    async def fail_from_exception(self, task_id, exc):
        row = self.get(task_id)
        if not row or row["status"] in TERMINAL_STATUSES:
            return
        saved = self._set(task_id, status="failed", stage="finished", completed_at=utc_now(), error_code=getattr(exc, "code", "GENERATION_FAILED"), error_message=str(exc)[:4000])
        if saved:
            self._log_status(saved)

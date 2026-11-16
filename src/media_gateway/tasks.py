from __future__ import annotations
import asyncio
import io
import json
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any
from PIL import Image
from .comfy import ComfyUIClient, ComfyUIError
from .config import Settings
from .admin_store import AdminStore
from .audit import safe_json
from .media import MediaInputError, externalize_inline_media, materialize_request, task_input_path
from .storage import TaskStore, utc_now
from .workflow import WorkflowError, build_graph
from .images import build_image_graph
from .context_ir import run_context_ir, LLMError
from .image_ir import run_image_ir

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
        if not request.get("inputs_prepared") and not row.get("comfy_prompt_id"):
            if not self._set(task_id, status="running", stage="preparing_inputs", started_at=row.get("started_at") or utc_now()):
                return
            request = await materialize_request(
                request,
                self.settings,
                task_id,
                store=self.store,
                chat_admin=self.admin,
            )
            request["inputs_prepared"] = True
            if not self._set(task_id, request_json=json.dumps(request, ensure_ascii=False)):
                return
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
            if request.get("request_log_id"):
                self.admin.update_request_log(request["request_log_id"], ir_json=ir_result)
        if self.is_cancelled(task_id):
            return
        client = await self._client_for_request(request)
        kind = request.get("media_type", row["object"])
        count = request.get("n", 1) if kind == "image" else 1
        assets = (row.get("output") or {}).get("assets", [])
        uploaded = None
        for iteration in range(len(assets), count):
            current = self.get(task_id)
            if not current or current["status"] in TERMINAL_STATUSES:
                return
            pid = current.get("comfy_prompt_id")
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
                        self._set(task_id, stage="submission_unknown")
                        submission.update(status="submission_unknown", error=str(exc))
                    else:
                        pid = actual
                        self._set(task_id, comfy_prompt_id=pid, stage="generating")
                        submission.update(status="accepted", prompt_id=pid)
                    path.write_text(json.dumps(submission, ensure_ascii=False, indent=2), encoding="utf-8")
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
                        with Image.open(io.BytesIO(data)) as image:
                            image.load()
                            info.update(width=image.width, height=image.height)
                            if image.size != (request["width"], request["height"]):
                                raise ComfyUIError(f"图片实际尺寸 {image.size} 与请求 {(request['width'], request['height'])} 不一致", "OUTPUT_DIMENSION_MISMATCH")
                            if fmt == "jpeg":
                                image = image.convert("RGB")
                            dest = io.BytesIO()
                            image.save(dest, format=fmt.upper())
                            data = dest.getvalue()
                        ext, mime = "." + fmt, "image/" + fmt
                    else:
                        ext, mime = Path(output.filename).suffix or ".mp4", output.mime_type
                        info.update(width=request["width"], height=request["height"], duration=request["seconds"])
                    path = folder / "outputs" / (out_id + ext)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temp = path.with_suffix(path.suffix + ".tmp")
                    temp.write_bytes(data)
                    temp.replace(path)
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

    async def fail_from_exception(self, task_id, exc):
        row = self.get(task_id)
        if not row or row["status"] in TERMINAL_STATUSES:
            return
        saved = self._set(task_id, status="failed", stage="finished", completed_at=utc_now(), error_code=getattr(exc, "code", "GENERATION_FAILED"), error_message=str(exc)[:4000])
        if saved:
            self._log_status(saved)

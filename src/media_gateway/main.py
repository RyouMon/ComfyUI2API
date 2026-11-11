from __future__ import annotations

import json
import hashlib
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import Response, FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .admin_store import AdminStore
from .official_skills import SKILL_ID, read_official
from .audit import enrich_detail, safe_json
from .comfy import ComfyUIClient, ComfyUIError
from .config import Settings
from .context_ir import LLMError
from .models import VideoRequest, normalize_video_request, workflow_summaries
from .storage import TaskStore
from .tasks import TaskManager, task_payload


_CONFIG_TABLES: dict[str, str] = {
    "comfyui-instances": "comfyui_instances",
    "llm-providers": "llm_providers",
    "video-models": "video_models",
    "model-guides": "model_guides",
}


def _check_auth(request: Request, settings: Settings) -> None:
    if not settings.gateway_auth_enabled:
        return
    header = request.headers.get("authorization", "")
    expected = f"Bearer {settings.gateway_token}"
    if header != expected and request.headers.get("x-gateway-token") != settings.gateway_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Gateway token 无效")


def _model_id(body: VideoRequest, settings: Settings) -> str:
    raw = (body.model or settings.default_model).strip()
    return {
        "minimaxh3-local-context-lr": "minimaxh3-local-context-ir",
        "minimmaxh3-local-context-lr": "minimaxh3-local-context-ir",
        "minimax-h3-easy-unified-v1": "minimaxh3",
    }.get(raw, raw)


def _raw_body(body: VideoRequest) -> dict[str, Any]:
    return body.model_dump(by_alias=True, exclude_none=True)


def _admin_secret_payload(admin: AdminStore, table: str, item_id: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    merged = dict(payload)
    if item_id and table in {"llm_providers", "video_models"}:
        current = admin.get_raw(table, item_id) or {}
        if table == "llm_providers" and not str(merged.get("api_key") or "").strip():
            merged["api_key"] = current.get("api_key", "")
        if table == "video_models" and not str(merged.get("comfyui_token") or "").strip():
            merged["comfyui_token"] = current.get("comfyui_token", "")
    return merged


def _safe_normalized_for_log(normalized: dict[str, Any]) -> dict[str, Any]:
    result = {key: value for key, value in normalized.items() if key not in {"comfyui_token"}}
    workflows = result.get("workflows")
    if isinstance(workflows, list):
        result["workflows"] = [
            {key: value for key, value in item.items() if key != "comfyui_token"}
            for item in workflows
            if isinstance(item, dict)
        ]
    return result


def _frontend_routes(app: FastAPI, settings: Settings) -> None:
    frontend = settings.frontend_dir
    index = frontend / "index.html"
    assets = frontend / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/", include_in_schema=False, response_model=None)
    @app.get("/ui", include_in_schema=False, response_model=None)
    async def frontend_index() -> FileResponse | dict[str, str]:
        if index.is_file():
            return FileResponse(index)
        return {"service": settings.service_name, "message": "管理台尚未构建，请运行 frontend build"}

    @app.get("/ui/{path:path}", include_in_schema=False, response_model=None)
    async def frontend_fallback(path: str) -> FileResponse | dict[str, str]:
        if index.is_file():
            return FileResponse(index)
        return {"service": settings.service_name, "message": "管理台尚未构建"}


def create_app(
    settings: Settings | None = None,
    comfy_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        resolved_settings.ensure_directories()
        store = TaskStore(resolved_settings.db_path)
        admin = AdminStore(resolved_settings.db_path)
        admin.open()
        admin.seed_defaults(resolved_settings)
        admin.migrate_instances()
        admin.migrate_guides()
        comfy = ComfyUIClient(resolved_settings, transport=comfy_transport)
        manager = TaskManager(resolved_settings, store, comfy, admin=admin)
        await manager.start()
        app.state.settings = resolved_settings
        app.state.manager = manager
        app.state.admin = admin
        try:
            yield
        finally:
            await manager.stop()
            admin.close()

    app = FastAPI(
        title=resolved_settings.service_name,
        version="1.0.0",
        description="ComfyUI2API：创意生成 API 网关 for ComfyUI。将 ComfyUI API JSON 工作流封装为可配置模型，提供统一的对话 UI、HTTP API、Context IR 和任务管理。",
        lifespan=lifespan,
    )
    _frontend_routes(app, resolved_settings)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "comfyui2api", "version": "1.0.0"}

    @app.get("/readyz")
    async def readyz(request: Request) -> dict[str, Any]:
        manager: TaskManager = request.app.state.manager
        try:
            system = await manager.comfy.system_stats()
        except ComfyUIError as exc:
            raise HTTPException(status_code=503, detail={"code": exc.code, "message": str(exc)}) from exc
        return {"status": "ready", "service": "comfyui2api", "comfyui": system.get("system", {})}

    @app.get("/v1/models")
    async def models(request: Request) -> dict[str, Any]:
        settings = request.app.state.settings
        admin: AdminStore = request.app.state.admin
        _check_auth(request, settings)
        data = []
        for profile in admin.list_video_models():
            if not profile.get("enabled"):
                continue
            data.append(
                {
                    "id": profile["id"],
                    "object": "model",
                    "type": "video",
                    "label": profile["name"],
                    "description": profile.get("description", ""),
                    "context_ir": profile.get("context_ir_enabled", False),
                    "mode": [m["request_mode"] for m in profile["capabilities"]["modes"]],
                    "capabilities": profile["capabilities"],
                    "audio": True,
                    "ratios": profile["capabilities"]["ratios"],
                    "resolutions": profile["capabilities"]["resolutions"],
                    "duration": profile["capabilities"]["duration"],
                    "sampling_profiles": ["h3-larry6", "h3-native25"],
                    "workflows": workflow_summaries(profile, settings),
                }
            )
        return {"object": "list", "data": data}

    @app.post("/v1/videos", status_code=status.HTTP_202_ACCEPTED)
    async def create_video(request: Request, body: VideoRequest, idempotency_key: str | None = Header(default=None, description="重试同一次创建时复用此标识，避免重复创建；修改参数或重新生成时使用新标识。")) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        key = (idempotency_key or "").strip()
        if not key:
            return await _create_video(request, body)
        if len(key) > 200:
            raise HTTPException(status_code=400, detail="Idempotency-Key 最多 200 个字符")
        task_id = "vid_" + hashlib.sha256(key.encode()).hexdigest()[:32]
        fingerprint = hashlib.sha256(json.dumps(_raw_body(body), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        manager: TaskManager = request.app.state.manager
        # Serialize acceptance (not generation) so two retries cannot enqueue twice.
        # The identity and fingerprint live in the task row and survive restarts.
        async with manager.creation_lock:
            existing = manager.get(task_id)
            if existing:
                if existing["request"].get("client_request_fingerprint") != fingerprint:
                    raise HTTPException(status_code=409, detail="此请求标识已用于不同的生成参数，请使用新的 Idempotency-Key")
                return task_payload(existing)
            return await _create_video(request, body, task_id=task_id, fingerprint=fingerprint)

    async def _create_video(request: Request, body: VideoRequest, *, task_id: str | None = None, fingerprint: str | None = None) -> dict[str, Any]:
        settings = request.app.state.settings
        admin: AdminStore = request.app.state.admin
        manager: TaskManager = request.app.state.manager
        _check_auth(request, settings)
        model_id = _model_id(body, settings)
        raw = _raw_body(body)
        log_id = admin.create_request_log(model_id=model_id, mode="direct", input_data=raw, normalized={})
        try:
            profile = admin.get_with_secrets("video_models", model_id)
            if not profile or not profile.get("enabled"):
                raise ValueError(f"视频模型不存在或已停用：{model_id}")
            normalized = normalize_video_request(body, settings, profile)
            if profile.get("context_ir_enabled"):
                admin.update_request_log(log_id, mode="context-ir")
            normalized["request_log_id"] = log_id
            admin.update_request_log(log_id, normalized_json=_safe_normalized_for_log(normalized), status="submitting")
            if fingerprint:
                normalized["client_request_fingerprint"] = fingerprint
            row = await manager.create(normalized, task_id=task_id)
            # The worker owns status after the queue handoff.
        except (ValueError, LLMError) as exc:
            admin.update_request_log(log_id, status="failed", error_message=str(exc))
            code = getattr(exc, "code", "VIDEO_REQUEST_INVALID")
            raise HTTPException(status_code=422, detail={"code": code, "message": str(exc)}) from exc
        except Exception as exc:
            admin.update_request_log(log_id, status="failed", error_message=str(exc))
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # Once the task has been accepted, the worker owns it. A browser route change
        # or client disconnect must not cancel the task; cancellation is explicit via
        # POST /v1/videos/{task_id}/cancel (or cancel_on_disconnect=true on the event API).
        return task_payload(row)

    @app.get("/v1/videos/{task_id}")
    async def get_video(request: Request, task_id: str) -> dict[str, Any]:
        settings = request.app.state.settings
        _check_auth(request, settings)
        row = request.app.state.manager.get(task_id)
        if row is None:
            raise HTTPException(status_code=404, detail="视频任务不存在")
        return task_payload(row)

    @app.get("/v1/tasks/{task_id}")
    async def get_task_alias(request: Request, task_id: str) -> dict[str, Any]:
        return await get_video(request, task_id)

    @app.get("/v1/videos/{task_id}/content")
    async def video_content(request: Request, task_id: str) -> FileResponse:
        settings = request.app.state.settings
        _check_auth(request, settings)
        row = request.app.state.manager.get(task_id)
        if row is None:
            raise HTTPException(status_code=404, detail="视频任务不存在")
        if row["status"] != "completed" or not row.get("video_path"):
            raise HTTPException(status_code=409, detail="视频尚未完成")
        path = Path(row["video_path"]).resolve()
        roots = [(settings.data_dir / "videos").resolve(), settings.task_dir(task_id).resolve()]
        if not any(path.is_relative_to(root) for root in roots):
            raise HTTPException(status_code=500, detail="视频输出路径无效")
        if not path.is_file():
            raise HTTPException(status_code=404, detail="视频文件不存在")
        return FileResponse(path, media_type=(row.get("output") or {}).get("videos", [{}])[0].get("mime_type", "video/mp4"), filename=f"{task_id}.mp4")

    @app.post("/v1/videos/{task_id}/cancel")
    async def cancel_video(request: Request, task_id: str) -> dict[str, Any]:
        settings = request.app.state.settings
        _check_auth(request, settings)
        row = await request.app.state.manager.cancel(task_id, "api_request")
        if row is None:
            raise HTTPException(status_code=404, detail="视频任务不存在")
        return task_payload(row)

    @app.post("/v1/tasks/{task_id}/cancel")
    async def cancel_task_alias(request: Request, task_id: str) -> dict[str, Any]:
        return await cancel_video(request, task_id)

    @app.get("/v1/videos/{task_id}/events")
    async def video_events(request: Request, task_id: str, cancel_on_disconnect: bool = False) -> StreamingResponse:
        settings = request.app.state.settings
        _check_auth(request, settings)
        manager: TaskManager = request.app.state.manager
        if manager.get(task_id) is None:
            raise HTTPException(status_code=404, detail="视频任务不存在")

        async def event_stream():
            async for row in manager.watch(task_id, cancel_on_disconnect=cancel_on_disconnect):
                payload = task_payload(row)
                yield f"event: task\ndata: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"

        return StreamingResponse(event_stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive", "X-Accel-Buffering": "no"})

    @app.get("/v1/tasks/{task_id}/events")
    async def task_events_alias(request: Request, task_id: str, cancel_on_disconnect: bool = False) -> StreamingResponse:
        return await video_events(request, task_id, cancel_on_disconnect)

    @app.get("/admin/bootstrap")
    async def admin_bootstrap(request: Request) -> dict[str, Any]:
        settings = request.app.state.settings
        admin: AdminStore = request.app.state.admin
        _check_auth(request, settings)
        from .model_variants import llm_options
        providers = {p["id"]: p for p in admin.list_llm_providers()}
        models = [{**p, "ir_llms": llm_options(p, providers)} for p in admin.list_video_models()]
        return {"service": settings.service_name, "version": "1.0.0", "counts": admin.counts(), "comfyuiInstances": admin.list_comfyui_instances(), "llmProviders": list(providers.values()), "videoModels": models, "skills": admin.list_skills(), "systemPrompts": admin.list_system_prompts(), "modelGuides": admin.list_guides(), "maxMediaBytes": settings.max_media_bytes, "understandingDefaults": {"vision_provider_id": settings.media_vision_provider_id, "asr_provider_id": settings.media_asr_provider_id, "asr_model": settings.media_asr_model}}

    @app.get("/admin/export/toonflow.ts", response_model=None)
    async def export_toonflow(request: Request):
        settings = request.app.state.settings
        _check_auth(request, settings)
        from .toonflow_export import render_toonflow
        from fastapi.responses import Response
        return Response(render_toonflow(request.app.state.admin, settings), media_type="text/plain; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="mediaGateway.ts"'})

    @app.get("/admin/requests")
    async def admin_requests(request: Request, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        settings = request.app.state.settings
        _check_auth(request, settings)
        return {"data": request.app.state.admin.list_request_logs(limit, offset)}

    @app.get("/admin/requests/{log_id}")
    async def admin_request(request: Request, log_id: str) -> dict[str, Any]:
        settings = request.app.state.settings
        _check_auth(request, settings)
        detail = request.app.state.admin.get_request_log(log_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="请求日志不存在")
        detail = enrich_detail(detail, settings.data_dir)
        if detail.get("task_id"):
            detail["events"] = request.app.state.manager.store.events(detail["task_id"])
        return detail

    @app.get("/admin/tasks/{task_id}/detail")
    async def task_detail(request: Request, task_id: str) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        task = request.app.state.manager.get(task_id)
        log_id = (task or {}).get("request", {}).get("request_log_id")
        if not log_id:
            raise HTTPException(status_code=404, detail="任务尚无请求日志")
        return await admin_request(request, log_id)

    @app.get("/admin/tasks/{task_id}/understanding")
    async def understanding_report(request: Request, task_id: str) -> dict[str, Any]:
        settings = request.app.state.settings
        _check_auth(request, settings)
        if request.app.state.manager.get(task_id) is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        path = settings.data_dir / "tasks" / task_id / "understanding" / "manifest.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="此任务尚无素材理解报告")
        return json.loads(path.read_text(encoding="utf-8"))

    @app.get("/admin/tasks/{task_id}/understanding/artifacts/{artifact:path}")
    async def understanding_artifact(request: Request, task_id: str, artifact: str) -> FileResponse:
        settings = request.app.state.settings
        _check_auth(request, settings)
        if request.app.state.manager.get(task_id) is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        folder = (settings.data_dir / "tasks" / task_id / "understanding").resolve()
        path = (folder / artifact).resolve()
        try:
            path.relative_to(folder)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="预处理产物不存在") from exc
        if not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".wav", ".mp3", ".ogg"}:
            raise HTTPException(status_code=404, detail="预处理产物不存在")
        return FileResponse(path, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    @app.get("/admin/tasks/{task_id}/files/{artifact:path}")
    async def task_artifact(request: Request, task_id: str, artifact: str):
        settings = request.app.state.settings
        _check_auth(request, settings)
        if request.app.state.manager.get(task_id) is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        folder = (settings.data_dir / "tasks" / task_id).resolve()
        path = (folder / artifact).resolve()
        try:
            path.relative_to(folder)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="任务文件不存在") from exc
        if not path.is_file() or path.suffix.lower() not in {".json", ".jpg", ".jpeg", ".png", ".webp", ".mp4", ".webm", ".mov", ".wav", ".mp3", ".ogg"}:
            raise HTTPException(status_code=404, detail="任务文件不存在")
        if path.suffix.lower() == ".json":
            return JSONResponse(safe_json(json.loads(path.read_text(encoding="utf-8"))),
                                headers={"Content-Disposition": f'attachment; filename="{path.name}"'})
        return FileResponse(path, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    @app.get("/admin/skills/{skill_id}/files/{artifact:path}")
    async def official_skill_file(request: Request, skill_id: str, artifact: str):
        _check_auth(request, request.app.state.settings)
        if skill_id != SKILL_ID:
            raise HTTPException(status_code=404, detail="技能文件不存在")
        try:
            return Response(read_official(artifact), media_type="text/plain; charset=utf-8")
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/admin/health")
    async def admin_health(request: Request) -> dict[str, Any]:
        settings = request.app.state.settings
        _check_auth(request, settings)
        manager: TaskManager = request.app.state.manager
        try:
            system = await manager.comfy.system_stats()
            comfy = {"ok": True, "system": system.get("system", {}), "devices": system.get("devices", [])}
        except ComfyUIError as exc:
            comfy = {"ok": False, "code": exc.code, "message": str(exc)}
        return {"service": "comfyui2api", "comfyui": comfy, "counts": request.app.state.admin.counts()}

    @app.get("/admin/comfyui-instances/{instance_id}/health")
    async def comfyui_instance_health(request: Request, instance_id: str):
        _check_auth(request, request.app.state.settings)
        instance = request.app.state.admin.get_with_secrets("comfyui_instances", instance_id)
        if not instance:
            raise HTTPException(status_code=404, detail="ComfyUI 实例不存在")
        from .instances import check_health
        return await check_health(request.app.state.settings, request.app.state.manager.comfy._transport, instance)

    def config_list_route(table: str, list_method: Callable[[AdminStore], list[dict[str, Any]]]):
        async def handler(request: Request) -> dict[str, Any]:
            _check_auth(request, request.app.state.settings)
            return {"data": list_method(request.app.state.admin)}
        return handler

    for route_name, table in _CONFIG_TABLES.items():
        list_method = {
            "comfyui_instances": AdminStore.list_comfyui_instances,
            "llm_providers": AdminStore.list_llm_providers,
            "video_models": AdminStore.list_video_models,
            "prompt_skills": AdminStore.list_skills,
            "system_prompts": AdminStore.list_system_prompts,
            "model_guides": AdminStore.list_guides,
        }[table]
        app.add_api_route(f"/admin/{route_name}", config_list_route(table, list_method), methods=["GET"], name=f"list_{route_name}", operation_id=f"list_{route_name}")

        async def create_config(request: Request, table: str = table) -> dict[str, Any]:
            _check_auth(request, request.app.state.settings)
            payload = await request.json()
            try:
                if table == "comfyui_instances" and payload.get("id") and request.app.state.admin.get(table, payload["id"]):
                    raise HTTPException(status_code=409, detail="实例 ID 已存在")
                return request.app.state.admin.upsert(table, dict(payload))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail={"code": "CONFIG_INVALID", "message": str(exc)}) from exc

        async def update_config(request: Request, item_id: str, table: str = table) -> dict[str, Any]:
            _check_auth(request, request.app.state.settings)
            payload = await request.json()
            try:
                if table == "comfyui_instances" and not request.app.state.admin.get(table, item_id):
                    raise HTTPException(status_code=404, detail="ComfyUI 实例不存在")
                return request.app.state.admin.upsert(table, _admin_secret_payload(request.app.state.admin, table, item_id, dict(payload)), item_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail={"code": "CONFIG_INVALID", "message": str(exc)}) from exc

        async def delete_config(request: Request, item_id: str, table: str = table) -> dict[str, Any]:
            _check_auth(request, request.app.state.settings)
            try:
                return {"deleted": request.app.state.admin.delete(table, item_id), "id": item_id}
            except ValueError as exc:
                raise HTTPException(status_code=409, detail={"code": "CONFIG_IN_USE", "message": str(exc)}) from exc

        async def get_config(request: Request, item_id: str, table: str = table):
            _check_auth(request, request.app.state.settings)
            item = request.app.state.admin.get(table, item_id)
            if not item:
                raise HTTPException(status_code=404, detail="配置不存在")
            if table == "comfyui_instances":
                from .instances import references
                item["models"] = references(request.app.state.admin, item_id)
            return item

        app.add_api_route(f"/admin/{route_name}/{{item_id}}", get_config, methods=["GET"], name=f"get_{route_name}", operation_id=f"get_{route_name}")

        app.add_api_route(f"/admin/{route_name}", create_config, methods=["POST"], name=f"create_{route_name}", operation_id=f"create_{route_name}")
        app.add_api_route(f"/admin/{route_name}/{{item_id}}", update_config, methods=["PATCH"], name=f"patch_{route_name}", operation_id=f"patch_{route_name}")
        app.add_api_route(f"/admin/{route_name}/{{item_id}}", update_config, methods=["PUT"], name=f"put_{route_name}", operation_id=f"put_{route_name}")
        app.add_api_route(f"/admin/{route_name}/{{item_id}}", delete_config, methods=["DELETE"], name=f"delete_{route_name}", operation_id=f"delete_{route_name}")

    from .public_api import router
    app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") not in {"/v1/models", "/v1/tasks/{task_id}", "/v1/tasks/{task_id}/cancel", "/v1/videos", "/v1/tasks/{task_id}/events", "/v1/videos/{task_id}/events"}]
    for route in app.routes:
        if getattr(route, "path", "").startswith("/admin/") or getattr(route, "path", "").startswith("/v1/videos/"):
            route.include_in_schema = False
    app.include_router(router)
    app.version = "1.0.0"
    app.description = "ComfyUI2API：图片与视频创建独立，任务队列、取消、详情和产物统一管理。Context IR 按模型指南执行。"

    @app.get("/admin/guide-presets", include_in_schema=False)
    async def guide_presets(request: Request):
        _check_auth(request, request.app.state.settings)
        from .guides import presets
        return {"data": presets()}

    from fastapi.exceptions import RequestValidationError
    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"error": {"code": "VALIDATION_ERROR", "message": "; ".join(e["msg"] for e in exc.errors()), "retryable": False, "details": [{"loc": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]}, "request_id": getattr(request.state, "request_id", "")})

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if not request.url.path.startswith("/v1/"):
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "HTTP_" + str(exc.status_code), "message": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content={"error": {**detail, "retryable": exc.status_code >= 500}, "request_id": getattr(request.state, "request_id", "")})

    @app.middleware("http")
    async def request_identity(request: Request, call_next):
        request.state.request_id = "req_" + __import__("uuid").uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if request.url.path == "/openapi.json" and request.query_params.get("download") == "true":
            response.headers["Content-Disposition"] = 'attachment; filename="comfyui2api.openapi.json"'
        return response

    return app


app = create_app()



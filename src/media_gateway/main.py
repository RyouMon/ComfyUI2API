from __future__ import annotations

import asyncio
import json
import hashlib
import re
import tempfile
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import Response, FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from .admin_store import AdminStore
from .auth import AuthService, require_auth
from .official_skills import SKILL_ID, read_official
from .audit import enrich_detail, safe_json
from .comfy import ComfyUIClient, ComfyUIError
from .config import Settings
from .llm import LLMError, OpenAICompatibleClient
from .models import VideoRequest, normalize_video_request, workflow_summaries
from .storage import TaskStore
from .tasks import TaskManager, task_payload
from .media import externalize_inline_media


_CONFIG_TABLES: dict[str, str] = {
    "comfyui-instances": "comfyui_instances",
    "llm-providers": "llm_providers",
    "video-models": "video_models",
    "model-guides": "model_guides",
}


def _check_auth(request: Request, settings: Settings) -> None:
    require_auth(request, settings)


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


def _request_log_ids(payload: Any) -> list[str]:
    if not isinstance(payload, dict) or not isinstance(payload.get("ids"), list):
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_INVALID", "message": "请求日志 ID 必须放在 ids 数组中"},
        )
    ids: list[str] = []
    for value in payload["ids"]:
        item = str(value or "").strip()
        if item and item not in ids:
            ids.append(item)
    if not ids:
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_EMPTY", "message": "至少选择一条请求日志"},
        )
    if len(ids) > 500:
        raise HTTPException(
            status_code=422,
            detail={"code": "REQUEST_LOG_IDS_TOO_MANY", "message": "一次最多处理 500 条请求日志"},
        )
    return ids


def _archive_component(value: str, fallback: str) -> str:
    candidate = str(value or "").strip()
    if candidate not in {".", ".."} and re.fullmatch(r"[A-Za-z0-9_.-]+", candidate):
        return candidate
    digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:16]
    return f"{fallback}-{digest}"


def _archive_json(value: Any) -> bytes:
    return json.dumps(safe_json(value), ensure_ascii=False, indent=2, default=str).encode("utf-8")


def _task_archive_folder(settings: Settings, task_id: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(task_id or "")):
        return None
    tasks_root = (settings.data_dir / "tasks").resolve()
    folder = (tasks_root / task_id).resolve()
    try:
        folder.relative_to(tasks_root)
    except ValueError:
        return None
    return folder if folder.is_dir() else None


def _write_task_archive_files(archive: zipfile.ZipFile, folder: Path, prefix: str) -> list[str]:
    names: list[str] = []
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(folder)
        except ValueError:
            continue
        archive_name = f"{prefix}/{relative.as_posix()}"
        archive.write(resolved, archive_name)
        names.append(archive_name)
    return names


def _remove_export_file(path: str) -> None:
    Path(path).unlink(missing_ok=True)


async def _auth_password(request: Request) -> str:
    """Read JSON and OAuth-style form credentials without requiring multipart."""
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith("application/x-www-form-urlencoded"):
        try:
            raw = (await request.body()).decode("utf-8")
            return str(parse_qs(raw).get("password", [""])[0] or "")
        except (UnicodeDecodeError, ValueError):
            return ""
    try:
        payload = await request.json()
    except (TypeError, ValueError):
        payload = {}
    return str(payload.get("password") or "") if isinstance(payload, dict) else ""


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
        admin = AdminStore(resolved_settings.db_path, resolved_settings.request_log_max_entries)
        admin.open()
        admin.seed_defaults(resolved_settings)
        admin.migrate_instances()
        admin.migrate_guides()
        # The control plane is the source of truth for ComfyUI connections.
        # Keep the environment-based client only as a compatibility fallback
        # for an empty/new database; managed deployments must not require a
        # duplicate COMFYUI_BASE_URL in .env just for readiness checks.
        managed_instance = next(
            (item for item in admin.list_comfyui_instances() if item.get("enabled")),
            None,
        )
        if managed_instance:
            instance = admin.get_with_secrets("comfyui_instances", managed_instance["id"])
            comfy = ComfyUIClient(
                resolved_settings,
                transport=comfy_transport,
                base_url=instance["base_url"],
                bearer_token=instance.get("comfyui_token", ""),
                auth_mode=instance.get("auth_mode", "bearer"),
                auth_username=instance.get("auth_username", "comfyui"),
                proxy_url=instance.get("proxy_url", ""),
                tls_verify=bool(instance.get("tls_verify", True)),
            )
        else:
            comfy = ComfyUIClient(resolved_settings, transport=comfy_transport)
        manager = TaskManager(resolved_settings, store, comfy, admin=admin)
        await manager.start()
        app.state.settings = resolved_settings
        app.state.auth = AuthService(resolved_settings)
        app.state.manager = manager
        app.state.thumbnail_slots = asyncio.Semaphore(2)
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

    @app.post("/auth/login", include_in_schema=False)
    async def auth_login(request: Request) -> JSONResponse:
        """Start the browser session with the single configured password."""
        auth: AuthService = request.app.state.auth
        if not auth.required:
            return JSONResponse({"authenticated": True, "required": False})
        password = await _auth_password(request)
        if not auth.verify_login_password(password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_PASSWORD", "message": "密码错误"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        response = JSONResponse({"authenticated": True, "required": True})
        auth.set_session_cookie(response)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/auth/password", include_in_schema=False)
    async def auth_change_password(request: Request) -> JSONResponse:
        """Change the browser password and invalidate existing sessions."""
        auth: AuthService = request.app.state.auth
        try:
            payload = await request.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "PASSWORD_PAYLOAD_INVALID", "message": "密码请求格式无效"},
            ) from exc
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "PASSWORD_PAYLOAD_INVALID", "message": "密码请求必须是对象"},
            )

        current_password = str(payload.get("current_password") or "")
        new_password = str(payload.get("new_password") or "")
        confirm_password = str(payload.get("confirm_password") or "")
        if not new_password:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "PASSWORD_EMPTY", "message": "新密码不能为空"},
            )
        if new_password != confirm_password:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "PASSWORD_MISMATCH", "message": "两次输入的新密码不一致"},
            )
        if auth.required and not auth.verify_login_password(current_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_PASSWORD", "message": "当前密码错误"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            auth.change_password(new_password)
        except OSError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"code": "PASSWORD_SAVE_FAILED", "message": "密码保存失败，请检查数据目录权限"},
            ) from exc

        response = JSONResponse(
            {"changed": True, "requires_login": True},
            headers={"Cache-Control": "no-store"},
        )
        auth.clear_session_cookie(response)
        return response

    @app.get("/auth/api-key/settings", include_in_schema=False)
    async def auth_api_key_settings(request: Request) -> JSONResponse:
        """Return the active API key for the authenticated security page."""
        auth: AuthService = request.app.state.auth
        auth.require(request)
        return JSONResponse(
            {
                "api_key": auth.api_key or "",
                "configured": bool(auth.api_key),
                "managed": auth.api_key_managed,
                "key_type": "long_lived" if auth.api_key else "not_configured",
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/auth/api-key/settings", include_in_schema=False)
    async def auth_change_api_key(request: Request) -> JSONResponse:
        """Save a new long-lived API key after password verification."""
        auth: AuthService = request.app.state.auth
        auth.require(request)
        try:
            payload = await request.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "API_KEY_PAYLOAD_INVALID", "message": "API Key 请求格式无效"},
            ) from exc
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "API_KEY_PAYLOAD_INVALID", "message": "API Key 请求必须是对象"},
            )

        current_password = str(payload.get("current_password") or "")
        api_key = payload.get("api_key")
        if not isinstance(api_key, str):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "API_KEY_EMPTY", "message": "API Key 不能为空"},
            )
        if auth.required and not auth.verify_login_password(current_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_PASSWORD", "message": "当前密码错误"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            auth.change_api_key(api_key)
        except ValueError as exc:
            code = "API_KEY_EMPTY" if not api_key else "API_KEY_INVALID"
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": code, "message": str(exc)},
            ) from exc
        except OSError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"code": "API_KEY_SAVE_FAILED", "message": "API Key 保存失败，请检查数据目录权限"},
            ) from exc

        return JSONResponse(
            {
                "changed": True,
                "api_key": auth.api_key,
                "key_type": "long_lived",
                "token_type": "bearer",
                "header": "Authorization: Bearer <api_key>",
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/auth/api-key", include_in_schema=False)
    @app.post("/auth/token", include_in_schema=False)
    async def auth_api_key(request: Request) -> JSONResponse:
        """Return the configured long-lived API key after password verification."""
        auth: AuthService = request.app.state.auth
        password = await _auth_password(request)
        if not auth.verify_login_password(password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_PASSWORD", "message": "密码错误"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not auth.api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "API_KEY_NOT_CONFIGURED", "message": "尚未配置 AUTH_API_KEY 或 GATEWAY_TOKEN"},
            )
        return JSONResponse(
            {
                "api_key": auth.api_key,
                "key_type": "long_lived",
                "token_type": "bearer",
                "header": "Authorization: Bearer <api_key>",
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/auth/session", include_in_schema=False)
    async def auth_session(request: Request) -> JSONResponse:
        auth: AuthService = request.app.state.auth
        if not auth.required:
            return JSONResponse({"authenticated": True, "required": False})
        if not auth.request_authenticated(request):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "UNAUTHORIZED", "message": "请先登录"},
            )
        return JSONResponse({"authenticated": True, "required": True})

    @app.post("/auth/logout", include_in_schema=False)
    async def auth_logout(request: Request) -> JSONResponse:
        auth: AuthService = request.app.state.auth
        response = JSONResponse({"authenticated": False})
        auth.clear_session_cookie(response)
        response.headers["Cache-Control"] = "no-store"
        return response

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
        task_id = task_id or "vid_" + hashlib.sha256((fingerprint or uuid.uuid4().hex).encode()).hexdigest()[:32]
        try:
            profile = admin.get_with_secrets("video_models", model_id)
            if not profile or not profile.get("enabled"):
                raise ValueError(f"视频模型不存在或已停用：{model_id}")
            normalized = normalize_video_request(body, settings, profile)
            normalized["original_request"] = raw
            if fingerprint:
                normalized["client_request_fingerprint"] = fingerprint
            # Move inline media to the task directory before writing the audit
            # row. The legacy endpoint otherwise duplicated the full Base64
            # request in SQLite before TaskManager could externalize it.
            normalized = externalize_inline_media(normalized, settings, task_id)
            log_id = admin.create_request_log(
                model_id=model_id,
                mode="context-ir" if profile.get("context_ir_enabled") else "direct",
                input_data=safe_json(normalized.get("original_request") or {}),
                normalized=safe_json(_safe_normalized_for_log(normalized)),
            )
            normalized["request_log_id"] = log_id
            admin.update_request_log(log_id, status="submitting")
            row = await manager.create(normalized, task_id=task_id)
            # The worker owns status after the queue handoff.
        except (ValueError, LLMError) as exc:
            if "log_id" in locals():
                admin.update_request_log(log_id, status="failed", error_message=str(exc))
            code = getattr(exc, "code", "VIDEO_REQUEST_INVALID")
            raise HTTPException(status_code=422, detail={"code": code, "message": str(exc)}) from exc
        except Exception as exc:
            if "log_id" in locals():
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
        path = Path(row["video_path"])
        if not path.is_absolute():
            path = settings.data_dir / path
        path = path.resolve()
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
        from .model_presets import model_presets
        providers = {p["id"]: p for p in admin.list_llm_providers()}
        models = [{**p, "ir_llms": llm_options(p, providers)} for p in admin.list_video_models()]
        return {"service": settings.service_name, "version": "1.0.0", "counts": admin.counts(), "comfyuiInstances": admin.list_comfyui_instances(), "llmProviders": list(providers.values()), "videoModels": models, "modelPresets": model_presets(), "skills": admin.list_skills(), "systemPrompts": admin.list_system_prompts(), "modelGuides": admin.list_guides(), "maxMediaBytes": settings.max_media_bytes, "understandingDefaults": {"vision_provider_id": settings.media_vision_provider_id, "asr_provider_id": settings.media_asr_provider_id, "asr_model": settings.media_asr_model}}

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

    @app.delete("/admin/requests")
    async def delete_admin_requests(request: Request) -> dict[str, Any]:
        settings = request.app.state.settings
        _check_auth(request, settings)
        try:
            payload = await request.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "REQUEST_LOG_IDS_INVALID", "message": "请求日志操作参数无效"},
            ) from exc
        ids = _request_log_ids(payload)
        deleted = request.app.state.admin.delete_request_logs(ids)
        return {
            "deleted": deleted,
            "count": len(deleted),
            "requested": len(ids),
            "message": "请求日志记录已永久删除，原始任务、素材、产物和事件数据仍已保留",
        }

    @app.post("/admin/requests/export", response_class=FileResponse)
    async def export_admin_requests(request: Request) -> FileResponse:
        settings = request.app.state.settings
        _check_auth(request, settings)
        try:
            payload = await request.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "REQUEST_LOG_IDS_INVALID", "message": "请求日志导出参数无效"},
            ) from exc
        ids = _request_log_ids(payload)
        records = request.app.state.admin.request_log_exports(ids)
        if not records:
            raise HTTPException(status_code=404, detail="没有可导出的请求日志")

        export_dir = settings.data_dir / "logs"
        export_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix="request-logs-",
            suffix=".zip",
            dir=export_dir,
            delete=False,
        ) as temporary:
            archive_path = Path(temporary.name)

        manifest: list[dict[str, Any]] = []
        data_root = settings.data_dir.resolve()
        try:
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for record in records:
                    log_id = str(record["id"])
                    prefix = f"requests/{_archive_component(log_id, 'request')}"
                    archive.writestr(f"{prefix}/request-log.json", _archive_json(record))
                    task_id = str(record.get("task_id") or "").strip()
                    task = request.app.state.manager.store.get(task_id) if task_id else None
                    file_names: list[str] = []
                    task_payload = dict(task) if task is not None else None
                    if task_payload is not None:
                        video_path = task_payload.get("video_path")
                        if video_path:
                            legacy_path = Path(str(video_path))
                            if not legacy_path.is_absolute():
                                legacy_path = data_root / legacy_path
                            legacy_path = legacy_path.resolve()
                            try:
                                legacy_relative = legacy_path.relative_to(data_root)
                            except ValueError:
                                task_payload["video_path"] = None
                            else:
                                task_payload["video_path"] = legacy_relative.as_posix()
                                if legacy_path.is_file() and not legacy_path.is_symlink():
                                    archive_name = f"{prefix}/files/legacy/{legacy_relative.as_posix()}"
                                    archive.write(legacy_path, archive_name)
                                    file_names.append(archive_name)
                        archive.writestr(f"{prefix}/task.json", _archive_json(task_payload))
                        archive.writestr(
                            f"{prefix}/events.json",
                            _archive_json(request.app.state.manager.store.events(task_id)),
                        )
                        folder = _task_archive_folder(settings, task_id)
                        if folder is not None:
                            file_names.extend(_write_task_archive_files(archive, folder, f"{prefix}/files/task"))

                    detail = request.app.state.admin.get_request_log(log_id)
                    if detail is not None:
                        if task_payload is not None:
                            detail["task"] = task_payload
                        detail = enrich_detail(detail, settings.data_dir)
                        if task_id:
                            detail["events"] = request.app.state.manager.store.events(task_id)
                        archive.writestr(f"{prefix}/detail.json", _archive_json(detail))

                    manifest.append({
                        "request_log_id": log_id,
                        "task_id": task_id or None,
                        "files": file_names,
                    })
                archive.writestr(
                    "manifest.json",
                    _archive_json({"version": 1, "requests": manifest}),
                )
        except Exception:
            archive_path.unlink(missing_ok=True)
            raise

        return FileResponse(
            archive_path,
            media_type="application/zip",
            filename="request-logs.zip",
            headers={"Cache-Control": "no-store"},
            background=BackgroundTask(_remove_export_file, str(archive_path)),
        )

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

    @app.get("/admin/chat/state")
    async def chat_state(request: Request) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        return request.app.state.admin.chat_state(request.app.state.settings)

    @app.post("/admin/chat/sessions/{session_id}/messages/pair")
    async def append_chat_pair(request: Request, session_id: str) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="会话消息请求必须是对象")
        try:
            message = request.app.state.admin.append_chat_pair(
                session_id,
                payload.get("user") or {},
                payload.get("assistant") or {},
                request.app.state.settings,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"message": message}

    @app.patch("/admin/chat/sessions/{session_id}/messages/{message_id}")
    async def update_chat_message(request: Request, session_id: str, message_id: str) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        payload = await request.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
            raise HTTPException(status_code=422, detail="会话消息请求必须包含 message 对象")
        try:
            message = request.app.state.admin.update_chat_message(
                session_id,
                message_id,
                payload["message"],
                request.app.state.settings,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if message is None:
            raise HTTPException(status_code=404, detail="会话消息不存在")
        return {"message": message}

    @app.patch("/admin/chat/sessions/{session_id}")
    async def update_chat_session(request: Request, session_id: str) -> dict[str, Any]:
        _check_auth(request, request.app.state.settings)
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="会话更新请求必须是对象")
        try:
            session = request.app.state.admin.update_chat_thread(session_id, payload)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if session is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        return {"thread": session}

    @app.get("/admin/chat/sessions/{session_id}/messages/{message_id}/media/{artifact:path}")
    async def chat_message_media(request: Request, session_id: str, message_id: str, artifact: str) -> FileResponse:
        _check_auth(request, request.app.state.settings)
        path = request.app.state.admin.chat_media_path(
            session_id, message_id, artifact, request.app.state.settings
        )
        if path is None:
            raise HTTPException(status_code=404, detail="会话素材不存在")
        return FileResponse(path, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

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

    @app.post("/admin/llm-providers/test")
    async def test_llm_provider(request: Request) -> dict[str, Any]:
        """Send a minimal request through an unsaved or saved LLM configuration."""
        _check_auth(request, request.app.state.settings)
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail={"code": "CONFIG_INVALID", "message": "LLM 提供商配置必须是对象"})

        provider = dict(payload)
        provider_id = str(provider.get("id") or "").strip()
        if provider_id:
            saved = request.app.state.admin.get_with_secrets("llm_providers", provider_id)
            if saved:
                provider = {**saved, **provider}
                if not str(payload.get("api_key") or "").strip():
                    provider["api_key"] = saved.get("api_key", "")

        model = str(provider.get("model") or "").strip()
        if not model and isinstance(provider.get("models"), list):
            for item in provider["models"]:
                candidate = item if isinstance(item, str) else item.get("model") if isinstance(item, dict) else ""
                if str(candidate or "").strip():
                    model = str(candidate).strip()
                    break
        provider["model"] = model

        started = time.perf_counter()
        try:
            await OpenAICompatibleClient(request.app.state.settings).complete(
                provider,
                [{"role": "user", "content": "请仅回复 OK。"}],
                max_tokens=8,
            )
        except LLMError as exc:
            status_code = 422 if exc.code in {"LLM_CONFIG_INVALID", "LLM_KEY_MISSING"} else 504 if exc.code == "LLM_TIMEOUT" else 502
            raise HTTPException(status_code=status_code, detail={"code": exc.code, "message": str(exc)}) from exc

        return {
            "ok": True,
            "message": "连接成功",
            "provider_id": provider_id or None,
            "model": model,
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }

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
                requested_id = str(payload.get("id") or "").strip() if isinstance(payload, dict) else ""
                if table == "comfyui_instances" and requested_id and request.app.state.admin.get(table, requested_id):
                    raise HTTPException(status_code=409, detail="实例 ID 已存在")
                if table == "llm_providers" and requested_id and request.app.state.admin.get(table, requested_id):
                    raise HTTPException(status_code=409, detail="LLM 提供商 ID 已存在")
                return request.app.state.admin.upsert(table, dict(payload))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail={"code": "CONFIG_INVALID", "message": str(exc)}) from exc

        async def update_config(request: Request, item_id: str, table: str = table) -> dict[str, Any]:
            _check_auth(request, request.app.state.settings)
            payload = await request.json()
            try:
                if table == "comfyui_instances" and not request.app.state.admin.get(table, item_id):
                    raise HTTPException(status_code=404, detail="ComfyUI 实例不存在")
                if table == "llm_providers" and not request.app.state.admin.get(table, item_id):
                    raise HTTPException(status_code=404, detail="LLM 提供商不存在")
                return request.app.state.admin.upsert(table, _admin_secret_payload(request.app.state.admin, table, item_id, dict(payload)), item_id)
            except ValueError as exc:
                status_code = 409 if "已存在" in str(exc) else 422
                raise HTTPException(status_code=status_code, detail={"code": "CONFIG_INVALID", "message": str(exc)}) from exc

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
    from .mcp_server import mcp_router
    app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") not in {"/v1/models", "/v1/tasks/{task_id}", "/v1/tasks/{task_id}/cancel", "/v1/videos", "/v1/tasks/{task_id}/events", "/v1/videos/{task_id}/events"}]
    for route in app.routes:
        if getattr(route, "path", "").startswith("/admin/") or getattr(route, "path", "").startswith("/v1/videos/"):
            route.include_in_schema = False
    app.include_router(router)
    app.include_router(mcp_router)
    app.version = "1.0.0"
    app.description = "ComfyUI2API：图片与视频创建独立，任务队列、取消、详情和产物统一管理。Context IR 按模型指南执行。"

    @app.get("/admin/guide-presets", include_in_schema=False)
    async def guide_presets(request: Request):
        _check_auth(request, request.app.state.settings)
        from .guides import presets
        return {"data": presets()}

    @app.get("/admin/model-presets", include_in_schema=False)
    async def admin_model_presets(request: Request):
        _check_auth(request, request.app.state.settings)
        from .model_presets import model_presets
        return {"data": model_presets()}

    from fastapi.exceptions import RequestValidationError
    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"error": {"code": "VALIDATION_ERROR", "message": "; ".join(e["msg"] for e in exc.errors()), "retryable": False, "details": [{"loc": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]}, "request_id": getattr(request.state, "request_id", "")})

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if not request.url.path.startswith("/v1/"):
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "HTTP_" + str(exc.status_code), "message": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content={"error": {**detail, "retryable": exc.status_code >= 500}, "request_id": getattr(request.state, "request_id", "")}, headers=exc.headers)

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



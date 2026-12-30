from __future__ import annotations

import uuid

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from comfyui2api.api.routes import auth, health, legacy
from comfyui2api.api.routes.admin import (
    chat,
    dashboard,
    guides,
    instances,
    models,
    providers,
    request_logs,
    tasks,
)
from comfyui2api.api.routes.v1 import images, videos
from comfyui2api.api.routes.v1 import models as catalog
from comfyui2api.api.routes.v1 import tasks as jobs
from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.core.config import Settings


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


def build_api(resolved_settings: Settings, lifespan, mcp_router: APIRouter) -> FastAPI:
    app = FastAPI(
        title=resolved_settings.service_name,
        version="1.0.0",
        description="ComfyUI2API：创意生成 API 网关 for ComfyUI。将 ComfyUI API JSON 工作流封装为可配置模型，提供统一的对话 UI、HTTP API、Context IR 和任务管理。",
        lifespan=lifespan,
    )
    _frontend_routes(app, resolved_settings)

    for routes in (auth, health, dashboard, request_logs, chat, tasks, guides, instances, providers, models):
        routes.register(app.router)
    app.include_router(legacy.router)
    for endpoints in (images, videos, catalog, jobs):
        app.include_router(endpoints.router)
    app.include_router(mcp_router)
    app.description = "ComfyUI2API：图片与视频创建独立，任务队列、取消、详情和产物统一管理。Context IR 按模型指南执行。"

    @app.get("/admin/guide-presets", include_in_schema=False)
    async def guide_presets(request: Request):
        _check_auth(request, request.app.state.settings)
        from comfyui2api.services.guides import guide_presets_for_admin
        return {"data": guide_presets_for_admin()}

    @app.get("/admin/model-presets", include_in_schema=False)
    async def admin_model_presets(request: Request):
        _check_auth(request, request.app.state.settings)
        from comfyui2api.workflows.presets import model_presets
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
        request.state.request_id = "req_" + uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if request.url.path == "/openapi.json" and request.query_params.get("download") == "true":
            response.headers["Content-Disposition"] = 'attachment; filename="comfyui2api.openapi.json"'
        return response

    return app

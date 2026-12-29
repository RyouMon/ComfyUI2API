"""The production v1 contract shared by image and video clients."""
from __future__ import annotations
import asyncio
import base64
import copy
import hashlib
import json
import math
import mimetypes
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse
import jsonschema
from PIL import Image
from fastapi import APIRouter, Request, Response, Header, HTTPException, Query, Depends
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBearer
from comfyui2api_contract.models import (ImageGenerationRequest, VideoGenerationRequest, Task, TaskList,
    TaskDetails, ModelList, ModelDescriptor, CancelRequest, RetryRequest, ErrorResponse)
from .models import VideoRequest, normalize_video_request, workflow_summaries
from .images import normalize_image_request, source_value
from .capabilities import model_capabilities
from .tasks import TERMINAL_STATUSES, TaskStateError, reported_progress
from .audit import safe_json, read_json, task_outputs
from .model_variants import variants, resolve_model, ir_snapshot
from .auth import require_auth
from .media import externalize_inline_media
from .thumbnails import output_thumbnail

security = HTTPBearer(auto_error=False, scheme_name="GatewayBearer")
router = APIRouter(dependencies=[Depends(security)], responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})


def fail(status: int, code: str, message: str):
    raise HTTPException(status, detail={"code": code, "message": message})


def authenticate(request: Request):
    require_auth(request, request.app.state.settings)


def get_row(request, task_id):
    authenticate(request)
    row = request.app.state.manager.get(task_id)
    if not row or row.get("deleted"):
        fail(404, "TASK_NOT_FOUND", "任务不存在或已删除")
    return row


def public_model(profile, settings, option=None):
    config = profile.get("config_json") or {}
    kind = config.get("media_type", "video")
    caps = dict(model_capabilities(profile))
    dim = caps.pop("custom_dimensions")
    caps["dimensions"] = {"custom": "custom" in caps["resolutions"], "width": {**dim, "default": max(1024, dim["min"])}, "height": {**dim, "default": max(1024, dim["min"])}}
    aliases = {"first": "first_frame", "last": "last_frame", "first_last": "first_last_frame"}
    caps["modes"] = [aliases.get(m["id"], m["id"]) for m in caps["modes"]]
    caps["defaults"]["mode"] = aliases.get(caps["defaults"]["mode"], caps["defaults"]["mode"])
    if kind == "image":
        caps.pop("duration", None)
        caps.pop("audio", None)
        caps["defaults"].pop("duration", None)
    else:
        raw_caps = model_capabilities(profile)
        ref_mode = next((m for m in raw_caps["modes"] if m["id"] == "reference"), None)
        caps["duration"]["default"] = caps["defaults"]["duration"]
        caps.update(
            max_reference_images=ref_mode["images"] if ref_mode is not None else 9,
            max_reference_videos=ref_mode["videos"] if ref_mode is not None else 3,
            max_reference_audios=ref_mode["audios"] if ref_mode is not None else 3,
            sampling_profiles=["h3-larry6", "h3-native25"],
            ref_image_sizes=["match", "1k", "1.5k", "2k", "original"],
        )
        caps["audio"].pop("description", None)
        caps["defaults"].update(generate_audio=caps["audio"]["default"], sampling_profile=settings.default_acceleration, ref_image_size="match")
    enabled = bool(option or profile.get("context_ir_enabled"))
    provider_id = (option or {}).get("provider_id") or (option or {}).get("id") or profile.get("ir_provider_id")
    return {"id": option["api_model_id"] if option else profile["id"], "base_model_id": profile["id"], "name": profile["name"] + (" · " + option["name"] if option else ""), "description": profile.get("description", ""), "type": kind,
            "context_ir": {"enabled": enabled, "execution": "local" if str(provider_id or "").startswith("local") else "online" if enabled else None, "visual_understanding": enabled, "audio_understanding": False, "provider_id": provider_id if enabled else None, "provider_name": option["name"] if option else None, "llm_model": option["model"] if option else None},
            "workflows": [{"id": w["id"], "name": w["name"], "description": w.get("description", "")} for w in workflow_summaries(profile, settings) if w.get("enabled", True)],
            "parameters_schema": config.get("parameters_schema") or {"type": "object", "properties": {}, "additionalProperties": False}, "capabilities": caps}


def task_view(row):
    request = row["request"]
    stage_map = {"uploading": "preparing_inputs", "building_workflow": "preparing_workflow", "submitting": "waiting_for_backend", "polling": "generating", "downloading": "saving_outputs", "recovered": "waiting_for_backend"}
    stage = "finished" if row["status"] in TERMINAL_STATUSES else stage_map.get(row.get("stage"), row.get("stage") or "queued")
    outputs = task_outputs(row["id"], row)
    cancellation = None
    if row.get("cancel_requested_at"):
        remote = (row.get("cancellation") or {}).get("comfyui") or {}
        cancellation = {"requested_at": row["cancel_requested_at"], "reason": row.get("cancel_reason"), "status": "confirmed" if row["status"] == "cancelled" else "failed" if remote.get("state") == "error" else "pending"}
        if remote.get("state") == "error":
            cancellation["error"] = {"code": remote.get("code", "CANCEL_FAILED"), "message": remote.get("message", "取消失败"), "retryable": True}
    return {"id": row["id"], "object": "generation.task", "type": row["object"], "model": row["model"], "status": "running" if row["status"] == "in_progress" else row["status"],
            "stage": stage, "progress": reported_progress(row), "version": row.get("version", 1), "created_at": row["created_at"], "updated_at": row["updated_at"], "started_at": row.get("started_at"), "finished_at": row.get("completed_at"),
            "outputs": outputs, "error": {"code": row["error_code"] or "GENERATION_FAILED", "message": row["error_message"] or "生成失败", "retryable": row.get("error_code") not in {"MEDIA_DURATION_LIMIT"}} if row["status"] == "failed" else None,
            "cancellation": cancellation, "metadata": request.get("metadata", {})}


def normalize_video(body, settings, profile):
    caps = public_model(profile, settings)["capabilities"]
    defaults = caps["defaults"]
    source = {"model": profile["id"], "prompt": next(c.text for c in body.content if c.type == "text"), "duration": body.duration or defaults["duration"], "ratio": body.ratio or defaults["ratio"], "resolution": body.resolution or defaults["resolution"], "width": body.width, "height": body.height, "seed": body.seed,
              "generate_audio": body.generate_audio, "refresh_media_understanding": body.refresh_media_understanding, "sampling_profile": body.sampling_profile, "workflow_id": body.workflow_id,
              "other": {**body.parameters, "ref_image_size": body.ref_image_size or "match"}, "images": [], "videos": [], "audios": []}
    mode_map = {"text": "text", "first_frame": "endFrameOptional", "last_frame": "startFrameOptional", "first_last_frame": "startEndRequired", "reference": "reference"}
    source["mode"] = mode_map[body.inferred_mode()]
    order = []
    for c in body.content:
        if c.type == "text":
            continue
        field = {"image_url": "images", "video_url": "videos", "audio_url": "audios"}[c.type]
        item = source_value(getattr(c, c.type).model_dump(exclude_none=True))
        if c.role in ("first_frame", "last_frame"):
            source["firstFrame" if c.role == "first_frame" else "lastFrame"] = item
        else:
            source[field].append(item)
            order.append({"type": field[:-1], "index": len(source[field])})
    source["referenceOrder"] = order
    if body.sampling_profile is not None and body.sampling_profile not in caps["sampling_profiles"]:
        raise ValueError("不支持的采样方案")
    normalized = normalize_video_request(VideoRequest.model_validate(source), settings, profile)
    normalized.update(model=body.model, media_type="video", metadata=body.metadata, parameters=body.parameters, explicit_workflow_id=body.workflow_id)
    normalized["input_roles"] = {}
    for kind in ("image", "video", "audio"):
        entries = [{"role": c.role, "content_index": i} for i, c in enumerate(body.content) if c.type == kind + "_url"]
        if kind == "image" and body.inferred_mode() in {"first_frame", "last_frame", "first_last_frame"}:
            entries.sort(key=lambda e: 0 if e["role"] == "first_frame" else 1)
        normalized["input_roles"][kind] = entries
    normalized["prompt"] = source["prompt"]
    return normalized


_GATEWAY_LOCAL_MEDIA_PATH_RE = re.compile(
    r"^/(?:admin/chat/sessions/[^/]+/messages/[^/]+/media/.+|v1/tasks/[A-Za-z0-9_-]+/(?:outputs|inputs)/[A-Za-z0-9_-]+)$"
)
_FINGERPRINT_VERSION = 2


def _origin_key(url: str) -> tuple[str, str, int] | None:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError:
        return None
    return scheme, parsed.hostname.lower(), port


def _gateway_origins(request: Request) -> list[str]:
    base = str(request.base_url).rstrip("/")
    origins = [base]
    fwd_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_host:
        scheme = fwd_proto if fwd_proto in {"http", "https"} else urlparse(base).scheme
        origins.append(f"{scheme}://{fwd_host}")
    elif fwd_proto in {"http", "https"}:
        parsed = urlparse(base)
        if parsed.netloc:
            origins.append(f"{fwd_proto}://{parsed.netloc}")
    return origins


def _canonicalize_media_url(url: str, origin_keys: set[tuple[str, str, int]]) -> str:
    if not isinstance(url, str) or not origin_keys:
        return url
    key = _origin_key(url)
    if key is None or key not in origin_keys:
        return url
    parsed = urlparse(url)
    if not _GATEWAY_LOCAL_MEDIA_PATH_RE.fullmatch(parsed.path):
        return url
    suffix = f"?{parsed.query}" if parsed.query else ""
    return f"gateway-local:{parsed.path}{suffix}"


def _canonicalize_media_source(source: Any, origin_keys: set[tuple[str, str, int]]) -> Any:
    if isinstance(source, dict) and isinstance(source.get("url"), str):
        canonical = _canonicalize_media_url(source["url"], origin_keys)
        if canonical != source["url"]:
            return {**source, "url": canonical}
    return source


def _canonicalize_request_for_fingerprint(raw: dict[str, Any], gateway_origins: list[str]) -> dict[str, Any]:
    origin_keys = {k for origin in gateway_origins if (k := _origin_key(origin)) is not None}
    if not origin_keys:
        return raw
    data = copy.deepcopy(raw)
    if isinstance(data.get("images"), list):
        data["images"] = [_canonicalize_media_source(item, origin_keys) for item in data["images"]]
    if "mask" in data:
        data["mask"] = _canonicalize_media_source(data["mask"], origin_keys)
    if isinstance(data.get("content"), list):
        for item in data["content"]:
            if not isinstance(item, dict):
                continue
            for key in ("image_url", "video_url", "audio_url"):
                if key in item:
                    item[key] = _canonicalize_media_source(item[key], origin_keys)
    return data


def _json_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _request_fingerprint(raw: dict[str, Any], gateway_origins: list[str]) -> str:
    return _json_sha256(_canonicalize_request_for_fingerprint(raw, gateway_origins))


def _fingerprint_matches(existing_request: dict[str, Any], canonical_fp: str, raw_fp: str) -> bool:
    stored = existing_request.get("client_request_fingerprint")
    if existing_request.get("client_request_fingerprint_version") == _FINGERPRINT_VERSION:
        return stored == canonical_fp
    if stored == canonical_fp or stored == raw_fp:
        return True
    original = existing_request.get("original_request")
    origin = existing_request.get("gateway_origin") or ""
    if isinstance(original, dict) and origin:
        return _request_fingerprint(original, [origin]) == canonical_fp
    return False


async def accept(request, response, body, kind, key, *, scope_path: str | None = None):
    authenticate(request)
    if not key or not key.strip() or len(key) > 200:
        fail(422, "IDEMPOTENCY_KEY_REQUIRED", "必须提供 1–200 字符的 Idempotency-Key")
    raw = body.model_dump(exclude_none=True)
    gateway_origins = _gateway_origins(request)
    gateway_origin = gateway_origins[0]
    raw_fingerprint = _json_sha256(raw)
    fingerprint = _request_fingerprint(raw, gateway_origins)
    # This deployment has one authenticated gateway identity. Client metadata is never an authorization scope.
    scope = "gateway:POST:" + (scope_path or request.url.path) + ":" + key
    task_id = "tsk_" + hashlib.sha256(scope.encode()).hexdigest()[:32]
    manager, admin = request.app.state.manager, request.app.state.admin
    async with manager.creation_lock:
        existing = manager.get(task_id)
        if existing:
            if not _fingerprint_matches(existing["request"], fingerprint, raw_fingerprint):
                fail(409, "IDEMPOTENCY_CONFLICT", "相同 Idempotency-Key 已用于不同的请求内容")
            if existing.get("deleted"):
                fail(410, "IDEMPOTENCY_TASK_DELETED", "原任务已删除；重新生成请使用新标识")
            response.status_code = 200
            response.headers["Idempotency-Replayed"] = "true"
            return task_view(existing)
        profile, _ = resolve_model(admin, body.model)
        if not profile or not profile.get("enabled") or (profile.get("config_json") or {}).get("media_type", "video") != kind:
            fail(422, "MODEL_CAPABILITY_MISMATCH", "模型不存在、停用或类型不匹配")
        try:
            schema = (profile.get("config_json") or {}).get("parameters_schema") or {"type": "object", "properties": {}, "additionalProperties": False}
            jsonschema.Draft202012Validator(schema).validate(body.parameters)
            normalized = normalize_image_request(body, request.app.state.settings, profile) if kind == "image" else normalize_video(body, request.app.state.settings, profile)
        except (ValueError, jsonschema.ValidationError) as exc:
            fail(422, "MODEL_CAPABILITY_MISMATCH", str(exc).split("\n")[0])
        # Legacy direct models without a configured provider remain direct;
        # every model saved by the current control plane has a provider-capable
        # Context IR path and therefore defaults to IR when the flag is omitted.
        use_context_ir = body.context_ir is not False and bool(profile.get("context_ir_enabled") or profile.get("ir_provider_id"))
        if not use_context_ir:
            normalized.update(context_ir_enabled=False, ir_provider_id=None, ir_model=None, ir_model_snapshot=None)
        else:
            normalized.update(context_ir_enabled=True, ir_provider_id=profile.get("ir_provider_id"), ir_model=profile.get("ir_model"), ir_model_snapshot=ir_snapshot(profile))
        normalized.update(
            gateway_origin=gateway_origin,
            client_request_fingerprint=fingerprint,
            client_request_fingerprint_version=_FINGERPRINT_VERSION,
            original_request=raw,
            base_model_id=profile["id"],
        )
        # Externalize media before the first audit INSERT. This keeps the
        # SQLite row free of multi-megabyte data URLs even if the process is
        # interrupted between log creation and task acceptance.
        normalized = externalize_inline_media(normalized, request.app.state.settings, task_id)
        log_id = admin.create_request_log(
            model_id=body.model,
            mode="context-ir" if use_context_ir else "direct",
            input_data=safe_json(normalized.get("original_request") or {}),
            normalized=safe_json(normalized),
        )
        normalized["request_log_id"] = log_id
        row = await manager.create(normalized, task_id=task_id)
    response.headers["Location"] = f"/v1/tasks/{task_id}"
    response.headers["Retry-After"] = "2"
    response.headers["Idempotency-Replayed"] = "false"
    return task_view(row)


@router.post("/v1/images/generations", tags=["图片生成"], response_model=Task, status_code=202, summary="创建图片生成任务", responses={200: {"model": Task}, 409: {"model": ErrorResponse}, 410: {"model": ErrorResponse}})
async def create_image(request: Request, response: Response, body: ImageGenerationRequest, idempotency_key: str = Header(min_length=1, max_length=200)):
    return await accept(request, response, body, "image", idempotency_key)

@router.post("/v1/videos/generations", tags=["视频生成"], response_model=Task, status_code=202, summary="创建视频生成任务", responses={200: {"model": Task}, 409: {"model": ErrorResponse}, 410: {"model": ErrorResponse}})
async def create_video(request: Request, response: Response, body: VideoGenerationRequest, idempotency_key: str = Header(min_length=1, max_length=200)):
    return await accept(request, response, body, "video", idempotency_key)

@router.get("/v1/models", tags=["模型目录"], response_model=ModelList, summary="列出图片与视频模型")
async def list_models(request: Request, type: Literal["image", "video"] | None = None):
    authenticate(request)
    models = [public_model(p, request.app.state.settings, option) for p, option in variants(request.app.state.admin)]
    return {"object": "list", "data": [m for m in models if type is None or m["type"] == type]}

@router.get("/v1/models/{model_id}", tags=["模型目录"], response_model=ModelDescriptor, summary="查看模型能力")
async def get_model(request: Request, model_id: str):
    authenticate(request)
    profile, option = resolve_model(request.app.state.admin, model_id)
    if not profile or not profile.get("enabled"):
        fail(404, "MODEL_NOT_FOUND", "模型不存在或已停用")
    result = public_model(profile, request.app.state.settings, option)
    result["id"] = model_id
    return result

@router.get("/v1/tasks", tags=["任务管理"], response_model=TaskList, summary="查询任务队列与历史")
async def list_tasks(request: Request, limit: int = Query(50, ge=1, le=100), cursor: str | None = None, type: Literal["image", "video"] | None = None, status: Literal["queued", "running", "cancelling", "completed", "failed", "cancelled"] | None = None, model: str | None = None, session_id: str | None = None, client_id: str | None = None):
    authenticate(request)
    filters = [type, status, model, session_id, client_id]
    before = None
    if cursor:
        try:
            saved = json.loads(base64.urlsafe_b64decode(cursor))
            if saved["filters"] != filters:
                raise ValueError()
            before = tuple(saved["before"])
        except Exception:
            fail(422, "INVALID_CURSOR", "游标无效或筛选条件发生变化")
    rows = request.app.state.manager.store.list_tasks(limit=limit + 1, before=before, media_type=type, status=status, model=model, session_id=session_id, client_id=client_id)
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = base64.urlsafe_b64encode(json.dumps({"before": [rows[-1]["created_at"], rows[-1]["id"]], "filters": filters}).encode()).decode() if more else None
    return {"object": "list", "data": [task_view(r) for r in rows], "next_cursor": next_cursor, "has_more": more}

@router.get("/v1/tasks/{task_id}", tags=["任务管理"], response_model=Task, summary="查看任务状态")
async def get_task(request: Request, task_id: str):
    return task_view(get_row(request, task_id))

@router.post("/v1/tasks/{task_id}/cancel", tags=["任务管理"], response_model=Task, summary="明确取消指定任务")
async def cancel_task(request: Request, task_id: str, body: CancelRequest | None = None):
    get_row(request, task_id)
    row = await request.app.state.manager.cancel(task_id, (body.reason if body else None) or "api_request")
    return task_view(row)


@router.post(
    "/v1/tasks/{task_id}/retry",
    tags=["任务管理"],
    response_model=Task,
    status_code=202,
    summary="从失败断点重试任务",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
async def retry_task(request: Request, response: Response, task_id: str, body: RetryRequest | None = None):
    get_row(request, task_id)
    try:
        row = await request.app.state.manager.retry(
            task_id,
            refresh_media_understanding=bool(body.refresh_media_understanding) if body else False,
        )
    except TaskStateError as exc:
        fail(409, exc.code, str(exc))
    if row is None:
        fail(404, "TASK_NOT_FOUND", "任务不存在或已删除")
    response.headers["Location"] = f"/v1/tasks/{task_id}"
    response.headers["Retry-After"] = "2"
    return task_view(row)


def input_assets(row):
    assets = []
    original = row["request"].get("original_request") or {}
    content = original.get("content", [])
    for field, kind in (("images", "image"), ("videos", "video"), ("audios", "audio")):
        typed = [(i, c) for i, c in enumerate(content) if c.get("type") == kind + "_url"]
        for index, entry in enumerate(row["request"].get(field) or [], 1):
            if entry.get("type") != "file":
                continue
            aid = kind + "-" + str(index)
            roles = row["request"].get("input_roles", {}).get(kind, [])
            role_info = roles[index-1] if len(roles) >= index else {"role": typed[index-1][1]["role"], "content_index": typed[index-1][0]} if len(typed) >= index else {"role": "reference_" + kind, "content_index": None}
            role = role_info["role"]
            assets.append({"id": aid, "type": kind, "name": entry.get("name"), "role": role, "content_index": role_info["content_index"], "reference_index": index, "url": f"/v1/tasks/{row['id']}/inputs/{aid}", "mime_type": entry.get("mime_type", "application/octet-stream")})
    return assets

def observation_view(report: dict) -> list[dict]:
    observations = []
    for item in report.get("assets", report.get("items", [])):
        visual = item.get("visual") or {}
        pages = item.get("visual_pages") or []
        summary = item.get("summary") or visual.get("description") or "\n".join(
            p.get("description", "") for p in pages if p.get("description")) or None
        limitations = item.get("limitations") or []
        if isinstance(limitations, str):
            limitations = [limitations]
        limitations = list(limitations) + list(visual.get("uncertainties") or [])
        for page in pages:
            limitations.extend(page.get("uncertainties") or [])
        if item.get("sampling", {}).get("sampled_not_every_frame"):
            limitations.append("视频观察来自覆盖首尾的抽帧网格，不代表逐帧理解。")
        audio_note = (item.get("audio") or {}).get("limitations")
        if audio_note:
            limitations.append(audio_note)
        status = item.get("status")
        cache = item.get("cache") if isinstance(item.get("cache"), dict) else None
        observations.append({"input_id": str(item.get("id") or item.get("type", "image") + "-" + str(item.get("index", 1))),
            "status": "completed" if status in ("complete", "completed") else "skipped" if status == "skipped" else "failed",
            "summary": summary, "limitations": limitations, "cached": cache.get("hit") if cache is not None else None})
    if report.get("status") == "failed" and report.get("current_asset") and not any(o["input_id"] == report["current_asset"] for o in observations):
        observations.append({"input_id": report["current_asset"], "status": "failed", "summary": None, "limitations": [str(report.get("error") or "素材理解失败")]})
    return observations


def _detail_original_request(request: Request, row: dict) -> dict:
    """Expose persisted file references as valid, authenticated API URLs.

    Task rows deliberately store only relative paths. ``TaskDetails`` keeps the
    original request schema for clients, whose source models require absolute
    HTTP(S) URLs, so translate the internal references at the response boundary.
    """
    original = copy.deepcopy(row["request"].get("original_request") or {})
    if not isinstance(original, dict):
        return {}
    base = str(request.base_url).rstrip("/")
    path_urls: dict[str, str] = {}
    for asset in input_assets(row):
        field = asset["type"] + "s"
        entries = row["request"].get(field) or []
        index = asset["reference_index"] - 1
        if index < len(entries) and isinstance(entries[index], dict) and entries[index].get("path"):
            path_urls[str(entries[index]["path"])] = base + asset["url"]

    def replace(value):
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            if value.get("type") == "file" and value.get("path"):
                path = str(value["path"])
                url = path_urls.get(path) or f"{base}/admin/tasks/{row['id']}/files/{quote(path, safe='/')}"
                result = {"url": url}
                if value.get("name"):
                    result["name"] = value["name"]
                return result
            return {key: replace(item) for key, item in value.items()}
        return value

    return replace(original)


@router.get("/v1/tasks/{task_id}/details", tags=["任务管理"], response_model=TaskDetails, summary="查看原始输入、IR 与工作流执行过程")
async def get_details(request: Request, task_id: str):
    row = get_row(request, task_id)
    req = row["request"]
    folder = request.app.state.settings.task_dir(task_id)
    ir = read_json(folder / "context_ir.json") or {}
    original = _detail_original_request(request, row)
    if not original:
        original = {"model": row["model"], "content": [{"type": "text", "text": row["prompt"]}], "duration": int(row["seconds"])}
    norm = {k: req.get(k) for k in ("model", "prompt", "negative_prompt", "workflow_id", "seed", "width", "height", "ratio", "resolution", "sampling_profile", "ref_image_size", "generate_audio", "n", "output_format")}
    norm.update(type=row["object"], mode=req.get("generation_mode", req.get("mode", "text")), duration=int(req.get("seconds", 0)) if row["object"] == "video" else None, parameters=req.get("parameters", {}))
    enabled = req.get("context_ir_enabled", False)
    report = ir.get("media_understanding") or req.get("media_understanding") or read_json(folder / "understanding" / "manifest.json") or {}
    observations = observation_view(report)
    stages = []
    for event in request.app.state.manager.store.events(task_id):
        stages.append({"stage": event["stage"] or "queued", "status": "failed" if event["status"] == "failed" else "completed", "started_at": event["at"], "output": {"status": event["status"], "progress": event["progress"]}})
    trace = read_json(folder / "ir_trace.json") or {}
    if trace:
        stages.append({"stage": "writing_prompt", "status": "completed" if trace.get("status") == "completed" else "failed" if trace.get("status") == "failed" else "running", "input": {"guide_id": (req.get("profile_config") or {}).get("guide_id"), "skills": safe_json(trace.get("skills", [])), "provider_model": trace.get("provider_model")}, "output": {"revised_prompt": ir.get("prompt"), "llm": trace.get("llm", {})}, "started_at": trace.get("started_at"), "finished_at": trace.get("completed_at"), "error": {"code": trace.get("error_code", "IR_PROTOCOL"), "message": trace["error"]} if trace.get("error") else None})
    stages.append({"stage": "preparing_workflow", "status": "completed" if row.get("comfy_prompt_id") else "pending", "output": {"prompt_id": row.get("comfy_prompt_id"), "bindings": safe_json((read_json(folder / "workflow_metadata.json") or {}).get("bindings", []))}})
    return {"task": task_view(row), "original_request": original, "inputs": input_assets(row), "normalized_request": norm, "context_ir": {"enabled": enabled, "status": "disabled" if not enabled else "completed" if req.get("context_ir_completed") else "failed" if row["status"] == "failed" else "pending" if row["status"] == "queued" else "running", "original_prompt": original.get("prompt") or next((c["text"] for c in original.get("content", []) if c.get("type") == "text"), ""), "revised_prompt": ir.get("prompt"), "selected_workflow_id": ir.get("workflow_id"), "media_observations": observations, "reference_plan": ir.get("references", []), "notes": ir.get("notes")}, "steps": stages}

@router.get("/v1/tasks/{task_id}/inputs/{input_id}", tags=["任务管理"], response_class=FileResponse, summary="读取任务素材")
async def get_input(request: Request, task_id: str, input_id: str):
    row = get_row(request, task_id)
    asset = next((a for a in input_assets(row) if a["id"] == input_id), None)
    if not asset:
        fail(404, "INPUT_NOT_FOUND", "任务素材不存在或尚未准备完毕")
    from .media import task_input_path
    entry = row["request"][asset["type"] + "s"][asset["reference_index"] - 1]
    path = task_input_path(request.app.state.settings.task_dir(task_id), entry)
    return FileResponse(path, media_type=asset["mime_type"])

@router.get("/v1/tasks/{task_id}/outputs/{output_id}", tags=["任务管理"], response_class=FileResponse, summary="预览或下载产物")
async def get_output(request: Request, task_id: str, output_id: str, download: bool = False,
                     thumbnail: bool = Query(False, description="以正方形 JPEG 预览图片或视频首帧；下载时仍返回原文件。")):
    row = get_row(request, task_id)
    asset = next((a for a in (row.get("output") or {}).get("assets", []) if a["id"] == output_id), None)
    if asset:
        path = request.app.state.settings.task_dir(task_id) / asset["path"]
    elif row.get("video_path") and output_id == "output-1":
        path = Path(row["video_path"])
        if not path.is_absolute():
            path = request.app.state.settings.data_dir / path
        asset = {"type": "video", "mime_type": "video/mp4", "filename": task_id + ".mp4"}
    else:
        fail(404, "OUTPUT_NOT_FOUND", "产物不存在或尚未完成")
    if not path.is_file():
        fail(404, "OUTPUT_NOT_FOUND", "产物文件不存在")
    if thumbnail and not download:
        if asset["type"] not in {"image", "video"}:
            fail(415, "THUMBNAIL_UNSUPPORTED", "此产物没有图像预览")
        try:
            async with request.app.state.thumbnail_slots:
                frame = await asyncio.to_thread(output_thumbnail, path, asset["type"])
        except (OSError, ValueError, subprocess.SubprocessError, Image.DecompressionBombError) as exc:
            raise HTTPException(422, detail={"code": "THUMBNAIL_UNAVAILABLE", "message": "无法读取产物缩略图"}) from exc
        return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})
    return FileResponse(path, media_type=asset["mime_type"], filename=asset["filename"] if download else None)

@router.delete("/v1/tasks/{task_id}", tags=["任务管理"], status_code=204, summary="删除已结束任务历史")
async def delete_task(request: Request, task_id: str):
    row = get_row(request, task_id)
    if row["status"] not in TERMINAL_STATUSES:
        fail(409, "TASK_NOT_TERMINAL", "运行中的任务不能删除，请明确取消后等待结束")
    request.app.state.manager.store.update(task_id, deleted=1)
    # Retain media while other task/session references may exist; tombstone prevents replay.
    return Response(status_code=204)

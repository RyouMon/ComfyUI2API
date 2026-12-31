"""The production v1 contract shared by image and video clients."""
from __future__ import annotations

import hashlib
import secrets

import jsonschema

from comfyui2api.core.audit import safe_json
from comfyui2api.media.storage import externalize_inline_media
from comfyui2api.services.idempotency import (
    _FINGERPRINT_VERSION,
    _fingerprint_matches,
    _json_sha256,
    _request_fingerprint,
)
from comfyui2api.services.task_queries import task_view
from comfyui2api.workflows.images import normalize_image_request, source_value
from comfyui2api.workflows.model_catalog import parameter_schema, public_model
from comfyui2api.workflows.normalization import VideoRequest, normalize_video_request
from comfyui2api.workflows.variants import (
    context_ir_enabled,
    ir_snapshot,
    resolve_model,
)


class GenerationError(ValueError):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _standalone_profile(body, profile):
    if len(body.content) != 2 or not any(item.type == "video_url" for item in body.content):
        raise ValueError("Tela 独立 Upscaler 只接受一个视频")
    if body.context_ir or body.refresh_media_understanding or any(
        value is not None for value in (body.seed, body.duration, body.sampling_profile, body.ref_image_size,
                                        body.width, body.height, body.resolution, body.ratio)
    ):
        raise ValueError("独立 Upscaler 不支持生成参数，尺寸与时长由源视频和倍率决定")
    # An upscaler is independent of the generator's text/frame/reference modes.
    config = {**profile["config_json"], "generation": {
        "modes": ["reference"], "max_videos": 1, "max_images": 0, "max_audios": 0,
    }, "ensure_audio_track": False}
    return {**profile, "config_json": config, "context_ir_enabled": False}


def normalize_video(body, settings, profile):
    if profile.get("plans") and body.parameters.get("tela_upscale") == "standalone":
        profile = _standalone_profile(body, profile)
    caps = public_model(profile, settings)["capabilities"]
    defaults = caps["defaults"]
    source = {"model": profile["id"], "prompt": next(c.text for c in body.content if c.type == "text"), "duration": body.duration or defaults["duration"], "ratio": body.ratio or defaults["ratio"], "resolution": body.resolution or defaults["resolution"], "width": body.width, "height": body.height, "seed": body.seed,
              "refresh_media_understanding": body.refresh_media_understanding, "sampling_profile": body.sampling_profile, "workflow_id": body.workflow_id,
              "other": {**body.parameters, "ref_image_size": body.ref_image_size or "match"}, "images": [], "videos": [], "audios": []}
    mode_map = {"text": "text", "first_frame": "endFrameOptional", "last_frame": "startFrameOptional", "first_last_frame": "startEndRequired", "reference": "reference"}
    source["mode"] = mode_map[body.inferred_mode()]
    _attach_content(source, body)
    if body.sampling_profile is not None and body.sampling_profile not in caps["sampling_profiles"]:
        raise ValueError("不支持的采样方案")
    normalized = normalize_video_request(VideoRequest.model_validate(source), settings, profile)
    normalized.update(model=body.model, media_type="video", metadata=body.metadata, parameters=body.parameters, explicit_workflow_id=body.workflow_id)
    normalized["input_roles"] = _roles(body)
    normalized["prompt"] = source["prompt"]
    return normalized



def _attach_content(source, body):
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


def _roles(body):
    roles = {}
    for kind in ("image", "video", "audio"):
        entries = [{"role": c.role, "content_index": i} for i, c in enumerate(body.content) if c.type == kind + "_url"]
        if kind == "image" and body.inferred_mode() in {"first_frame", "last_frame", "first_last_frame"}:
            entries.sort(key=lambda e: 0 if e["role"] == "first_frame" else 1)
        roles[kind] = entries
    return roles


def _apply_tela_plan(body, profile, request):
    plan = profile["plans"][0]
    if body.seed == 0:
        raise ValueError("Tela 使用 0 表示随机，请指定正种子或省略 seed")
    max_seed = 2**53 - request.get("n", 1)
    if body.seed is not None and body.seed > max_seed:
        raise ValueError("批量输出种子将超出范围，请调低 seed")
    if not 1 <= request["seed"] <= max_seed:
        request["seed"] = 1 + secrets.randbelow(max_seed)
    if getattr(body, "ref_image_size", None) not in (None, "match"):
        raise ValueError("Tela 参考图仅支持 match")
    sampling = getattr(body, "sampling_profile", None) or plan["default_sampling_profile"]
    choice = body.parameters.get("tela_upscale", plan.get("default_upscale", "off"))
    if request["media_type"] == "video" and choice != "standalone":
        request.update(sampling_profile=sampling, acceleration=sampling)
    model = plan["mode_models"].get(request["generation_mode"], plan["upstream_model"])
    request.update(
        backend_kind="tela", backend_id=plan["backend_id"], backend_name=profile["backend_name"],
        backend_signature=profile["backend_signature"], upstream_model=model,
        tela_options=dict(plan["sampling_profiles"][sampling]),
    )
    _apply_upscale(request, plan, choice)


def _apply_upscale(request, plan, choice):
    if choice == "standalone":
        request.update(tela_standalone=True, upstream_model=plan["upscaler"].split(":")[0],
                       tela_options={"upscaler": plan["upscaler"]})
        request.pop("sampling_profile", None)
        request.pop("acceleration", None)
    elif choice in ("upscaler", "latent-upscaler"):
        request["tela_options"][choice] = plan[choice.replace("-", "_")]
    if plan.get("upscaler") or plan.get("latent_upscaler"):
        request["parameters"] = {"tela_upscale": choice}


def _normalize_generation(body, kind, settings, profile):
    config = profile.get("config_json") or {}
    if not profile.get("enabled") or config.get("media_type", "video") != kind:
        raise GenerationError(422, "MODEL_CAPABILITY_MISMATCH", "模型不存在、停用或类型不匹配")
    try:
        schema = parameter_schema(profile)
        jsonschema.Draft202012Validator(schema).validate(body.parameters)
        normalize = normalize_image_request if kind == "image" else normalize_video
        normalized = normalize(body, settings, profile)
        if profile.get("plans"):
            _apply_tela_plan(body, profile, normalized)
    except (ValueError, jsonschema.ValidationError) as exc:
        raise GenerationError(422, "MODEL_CAPABILITY_MISMATCH", str(exc).split("\n")[0])
    enabled = not normalized.get("tela_standalone") and context_ir_enabled(profile, body.context_ir)
    normalized.update(
        context_ir_enabled=enabled,
        ir_provider_id=profile.get("ir_provider_id") if enabled else None,
        ir_model=profile.get("ir_model") if enabled else None,
        ir_model_snapshot=ir_snapshot(profile) if enabled else None,
    )
    return normalized


async def accept(manager, admin, settings, body, kind, key, origins, scope_path):
    if not key or not key.strip() or len(key) > 200:
        raise GenerationError(422, "IDEMPOTENCY_KEY_REQUIRED", "必须提供 1–200 字符的 Idempotency-Key")
    raw = body.model_dump(exclude_none=True)
    gateway_origin = origins[0]
    raw_fingerprint = _json_sha256(raw)
    fingerprint = _request_fingerprint(raw, origins)
    # This deployment has one authenticated gateway identity. Client metadata is never an authorization scope.
    scope = "gateway:POST:" + scope_path + ":" + key
    task_id = "tsk_" + hashlib.sha256(scope.encode()).hexdigest()[:32]
    async with manager.creation_lock:
        existing = manager.get(task_id)
        if existing:
            if not _fingerprint_matches(existing["request"], fingerprint, raw_fingerprint):
                raise GenerationError(409, "IDEMPOTENCY_CONFLICT", "相同 Idempotency-Key 已用于不同的请求内容")
            if existing.get("deleted"):
                raise GenerationError(410, "IDEMPOTENCY_TASK_DELETED", "原任务已删除；重新生成请使用新标识")
            return task_view(existing), True
        profile, _ = resolve_model(admin, body.model)
        normalized = _normalize_generation(body, kind, settings, profile or {})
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
        normalized = externalize_inline_media(normalized, settings, task_id)
        log_id = admin.create_request_log(
            model_id=body.model,
            mode="context-ir" if normalized["context_ir_enabled"] else "direct",
            input_data=safe_json(normalized.get("original_request") or {}),
            normalized=safe_json(normalized),
        )
        normalized["request_log_id"] = log_id
        row = await manager.create(normalized, task_id=task_id)
    return task_view(row), False

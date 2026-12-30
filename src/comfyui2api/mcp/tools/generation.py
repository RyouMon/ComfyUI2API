from __future__ import annotations

import uuid
from typing import Any
from urllib.parse import urlparse

from fastapi import Request

from comfyui2api.mcp.tools.common import (
    _enrich_task,
    _internal_origin,
    _opt_bool,
    _opt_float,
    _opt_str,
    _tool_error,
    _tool_success,
    _wait_for_terminal,
)
from comfyui2api.mcp.tools.previews import _collect_previews
from comfyui2api.schemas.images import ImageGenerationRequest
from comfyui2api.schemas.videos import VideoGenerationRequest
from comfyui2api.services.acceptance import accept
from comfyui2api.services.idempotency import (
    _GATEWAY_LOCAL_MEDIA_PATH_RE,
    _origin_key,
    gateway_origins,
)
from comfyui2api.services.task_queries import task_view


def _normalize_media_source(value: Any, request: Request) -> dict[str, Any]:
    """Accept string URL/data-URI/relative-gateway-path or {url, name?} object."""
    if isinstance(value, str):
        raw_url = value.strip()
        name = None
    elif isinstance(value, dict):
        raw_url = str(value.get("url") or "").strip()
        raw_name = value.get("name")
        name = str(raw_name).strip() if isinstance(raw_name, str) and raw_name.strip() else None
    else:
        raise ValueError("媒体输入必须是 URL/Data URI 字符串或包含 url 字段的对象")

    if not raw_url:
        raise ValueError("媒体 url 不能为空")

    raw_url = _gateway_url(raw_url, request)
    result: dict[str, Any] = {"url": raw_url}
    if name:
        result["name"] = name
    return result


def _gateway_url(raw_url, request):
    internal = _internal_origin(request)
    if raw_url.startswith("/"):
        parsed_rel = urlparse(raw_url)
        if _GATEWAY_LOCAL_MEDIA_PATH_RE.fullmatch(parsed_rel.path):
            raw_url = f"{internal}{parsed_rel.path}"
    elif raw_url.startswith(("http://", "https://")):
        origin_keys = {k for o in gateway_origins(str(request.base_url), request.headers) if (k := _origin_key(o)) is not None}
        key = _origin_key(raw_url)
        parsed_abs = urlparse(raw_url)
        if key is not None and key in origin_keys and _GATEWAY_LOCAL_MEDIA_PATH_RE.fullmatch(parsed_abs.path):
            raw_url = f"{internal}{parsed_abs.path}"

    return raw_url


def _build_video_content(arguments: dict[str, Any], request: Request) -> list[dict[str, Any]]:
    raw_content = arguments.get("content")
    if raw_content is not None:
        if not isinstance(raw_content, list):
            raise ValueError("content 必须是数组")
        return [_video_item(item, request) for item in raw_content]
    prompt = arguments.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("未提供 content 时必须传入非空 prompt")

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if arguments.get("first_frame") is not None:
        content.append(
            {
                "type": "image_url",
                "image_url": _normalize_media_source(arguments["first_frame"], request),
                "role": "first_frame",
            }
        )
    if arguments.get("last_frame") is not None:
        content.append(
            {
                "type": "image_url",
                "image_url": _normalize_media_source(arguments["last_frame"], request),
                "role": "last_frame",
            }
        )
    _append_references(arguments, content, request)
    return content


def _video_item(item, request):
    if not isinstance(item, dict):
        raise ValueError("content 中的每一项必须是对象")
    copied = dict(item)
    for media_key in ("image_url", "video_url", "audio_url"):
        if media_key in copied and copied[media_key] is not None:
            copied[media_key] = _normalize_media_source(copied[media_key], request)
    return copied


def _append_references(arguments, content, request):
    for field, item_type, media_key, role in (
        ("reference_images", "image_url", "image_url", "reference_image"),
        ("reference_videos", "video_url", "video_url", "reference_video"),
        ("reference_audios", "audio_url", "audio_url", "reference_audio"),
    ):
        items = arguments.get(field)
        if items is None:
            continue
        if not isinstance(items, list):
            raise ValueError(f"{field} 必须是数组")
        for ref in items:
            content.append(
                {
                    "type": item_type,
                    media_key: _normalize_media_source(ref, request),
                    "role": role,
                }
            )


def _image_request(arguments, request):
    req_data: dict[str, Any] = {}
    for key in (
        "model",
        "prompt",
        "negative_prompt",
        "ratio",
        "resolution",
        "width",
        "height",
        "n",
        "output_format",
        "seed",
        "context_ir",
        "refresh_media_understanding",
        "workflow_id",
        "parameters",
        "metadata",
    ):
        if key in arguments and arguments[key] is not None:
            req_data[key] = arguments[key]
    if "images" in arguments and arguments["images"] is not None:
        if not isinstance(arguments["images"], list):
            raise ValueError("images 必须是数组")
        req_data["images"] = [_normalize_media_source(item, request) for item in arguments["images"]]
    if "mask" in arguments and arguments["mask"] is not None:
        req_data["mask"] = _normalize_media_source(arguments["mask"], request)

    return ImageGenerationRequest.model_validate(req_data)


async def generate_image(request, arguments, protocol_version, on_progress):
    include_preview = _opt_str(arguments, "include_preview", "thumbnail")
    wait_timeout = _opt_float(arguments, "wait_timeout_seconds", 300.0, minimum=1.0, maximum=3600.0)
    if include_preview not in {"none", "thumbnail", "full"}:
        return _tool_error("VALIDATION_ERROR", "include_preview 仅支持 none、thumbnail 或 full", protocol_version=protocol_version)

    body = _image_request(arguments, request)
    return await _generate(request, arguments, protocol_version, on_progress, body, "image", wait_timeout, include_preview)


def _video_request(arguments, request):
    req_data = {"content": _build_video_content(arguments, request)}
    for key in (
        "model",
        "mode",
        "duration",
        "ratio",
        "resolution",
        "width",
        "height",
        "generate_audio",
        "sampling_profile",
        "ref_image_size",
        "seed",
        "context_ir",
        "refresh_media_understanding",
        "workflow_id",
        "parameters",
        "metadata",
    ):
        if key in arguments and arguments[key] is not None:
            req_data[key] = arguments[key]

    return VideoGenerationRequest.model_validate(req_data)


async def _generate(request, arguments, protocol_version, on_progress, body, kind, wait_timeout, include_preview):
    wait = _opt_bool(arguments, "wait", True)
    idem_key = _opt_str(arguments, "idempotency_key").strip() or f"mcp-{uuid.uuid4().hex}"
    state = request.app.state
    manager = state.manager
    accepted_view, replayed = await accept(
        manager, state.admin, state.settings, body, kind, idem_key,
        gateway_origins(str(request.base_url), request.headers),
        scope_path=f"/v1/{kind}s/generations",
    )
    task_id = accepted_view["id"]
    timed_out = False
    if wait:
        row, timed_out = await _wait_for_terminal(request, task_id, wait_timeout, on_progress=on_progress)
    else:
        row = manager.get(task_id)
    final_view = _enrich_task(request, task_view(row))
    previews, warnings = await _collect_previews(request, row, include_preview if wait else "none")
    payload = {
        "task": final_view,
        "idempotency_key": idem_key,
        "idempotency_replayed": replayed,
        "waited": wait,
        "timed_out": timed_out,
    }
    if warnings:
        payload["preview_warnings"] = warnings
    if final_view["status"] == "failed":
        return {
            **_tool_success(payload, protocol_version=protocol_version, extra_content=previews),
            "isError": True,
        }
    return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)


async def generate_video(request, arguments, protocol_version, on_progress):
    include_preview = _opt_str(arguments, "include_preview", "thumbnail")
    wait_timeout = _opt_float(arguments, "wait_timeout_seconds", 600.0, minimum=1.0, maximum=3600.0)
    if include_preview not in {"none", "thumbnail"}:
        return _tool_error("VALIDATION_ERROR", "视频 include_preview 仅支持 none 或 thumbnail", protocol_version=protocol_version)

    body = _video_request(arguments, request)
    return await _generate(request, arguments, protocol_version, on_progress, body, "video", wait_timeout, include_preview)

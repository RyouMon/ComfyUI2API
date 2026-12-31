from __future__ import annotations

import json
import secrets
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from comfyui2api.core.config import Settings
from comfyui2api.workflows.builder import (
    normalize_generation_mode,
    normalize_ratio,
    normalize_seconds,
    normalize_seed,
    resolve_dimensions,
)
from comfyui2api.workflows.capabilities import model_capabilities, validate_selection


class VideoRequest(BaseModel):
    model: str | None = None
    prompt: str
    duration: float | None = None
    seconds: float | None = None
    ratio: str | None = None
    resolution: str | None = None
    width: int | None = None
    height: int | None = None
    seed: int | None = None
    acceleration: str | None = None
    sampling_profile: str | None = None
    images: list[Any] = Field(default_factory=list)
    videos: list[Any] = Field(default_factory=list)
    audios: list[Any] = Field(default_factory=list)
    mode: Any = None
    first_frame: Any = Field(default=None, alias="firstFrame")
    last_frame: Any = Field(default=None, alias="lastFrame")
    reference_order: list[Any] = Field(default_factory=list, alias="referenceOrder")
    workflow_id: str | None = Field(default=None, alias="workflowId")
    generate_audio: bool | None = Field(default=None, alias="generateAudio")
    refresh_media_understanding: bool | None = Field(
        default=None, alias="refreshMediaUnderstanding"
    )
    watermark: bool | None = None
    other: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(populate_by_name=True, extra="allow")


def _configured_workflows(profile: dict, settings: Settings) -> list:
    raw = profile.get("workflows") or profile.get("workflows_json")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            raw = None
    if not isinstance(raw, list) or not raw:
        raw = [
            {
                "id": "default",
                "name": "默认工作流",
                "path": profile.get("workflow_path")
                or str(settings.workflow_template_path),
                "api_json": profile.get("api_json") or "",
                "input_bindings": profile.get("input_bindings") or [],
                "comfyui_url": profile.get("comfyui_url") or settings.comfyui_base_url,
                "comfyui_token": profile.get("comfyui_token")
                or settings.comfyui_bearer_token,
                "output_node_id": profile.get("output_node_id")
                or settings.output_node_id,
                "enabled": True,
            }
        ]
    return raw


def _workflow_source(item: dict) -> tuple[str, str]:
    path = str(item.get("path") or item.get("workflow_path") or "").strip()
    api_json = item.get("api_json") or ""
    if isinstance(api_json, dict):
        api_json = json.dumps(api_json, ensure_ascii=False, separators=(",", ":"))
    elif not isinstance(api_json, str):
        api_json = ""
    api_json = api_json.strip()
    return path, api_json


def _workflow_bindings(item: dict) -> list:
    bindings = item.get("input_bindings") or []
    if isinstance(bindings, str):
        try:
            bindings = json.loads(bindings)
        except (TypeError, ValueError, json.JSONDecodeError):
            bindings = []
    if not isinstance(bindings, list):
        bindings = []
    return bindings


def _workflow_connection(item: dict, profile: dict) -> dict:
    return {
        "comfyui_auth_mode": str(
            item.get("comfyui_auth_mode")
            or profile.get("comfyui_auth_mode")
            or "bearer"
        )
        .strip()
        .lower(),
        "comfyui_auth_username": str(
            item.get("comfyui_auth_username")
            or profile.get("comfyui_auth_username")
            or "comfyui"
        ).strip(),
        "comfyui_proxy_url": str(
            item.get("comfyui_proxy_url") or profile.get("comfyui_proxy_url") or ""
        ).strip(),
        "comfyui_tls_verify": bool(
            item.get("comfyui_tls_verify", profile.get("comfyui_tls_verify", True))
        ),
        "comfyui_instance_id": item.get("comfyui_instance_id"),
        "comfyui_instance_name": item.get("comfyui_instance_name"),
    }


def _workflow_endpoint(
    item: dict, profile: dict, settings: Settings, index: int
) -> dict:
    profile_url = str(profile.get("comfyui_url") or settings.comfyui_base_url).rstrip(
        "/"
    )
    profile_token = str(profile.get("comfyui_token", settings.comfyui_bearer_token))
    profile_output_node_id = str(
        profile.get("output_node_id") or settings.output_node_id
    )
    return {
        "comfyui_url": str(
            item.get("comfyui_url")
            or (profile_url if index == 0 else settings.comfyui_base_url)
        ).rstrip("/"),
        "comfyui_token": str(
            item.get("comfyui_token", profile_token if index == 0 else "")
        ),
        "output_node_id": str(
            item.get("output_node_id")
            or (profile_output_node_id if index == 0 else settings.output_node_id)
        ),
    }


def _workflow_items(
    profile: dict[str, Any], settings: Settings
) -> list[dict[str, Any]]:
    if profile.get("plans"):
        return [{"id": p["id"], "name": p["name"], "enabled": True} for p in profile["plans"]]
    raw = _configured_workflows(profile, settings)
    result: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        path, api_json = _workflow_source(item)
        if not path and not api_json:
            continue
        bindings = _workflow_bindings(item)
        result.append(
            {
                "id": str(item.get("id") or f"workflow-{index + 1}"),
                "name": str(
                    item.get("name") or item.get("id") or f"工作流 {index + 1}"
                ),
                "path": path,
                "api_json": api_json,
                "input_bindings": bindings,
                **_workflow_endpoint(item, profile, settings, index),
                **_workflow_connection(item, profile),
                "enabled": bool(item.get("enabled", True))
                and item.get("comfyui_instance_enabled") is not False,
            }
        )
    if not result or not any(item["enabled"] for item in result):
        raise ValueError(
            "ComfyUI 实例或工作流已停用，模型没有可用的 ComfyUI API JSON 工作流"
        )
    return result


def workflow_summaries(
    profile: dict[str, Any], settings: Settings
) -> list[dict[str, Any]]:
    if profile.get("plans"):
        return _workflow_items(profile, settings)
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "path": item["path"],
            "api_json_configured": bool(item.get("api_json")),
            "input_bindings": item.get("input_bindings", []),
            "enabled": item["enabled"],
            "comfyui_url": item["comfyui_url"],
            "output_node_id": item["output_node_id"],
        }
        for item in _workflow_items(profile, settings)
    ]


def _default_profile(settings: Settings) -> dict:
    return {
        "id": settings.default_model,
        "workflow_path": str(settings.workflow_template_path),
        "workflows": [
            {
                "id": "default",
                "name": "默认工作流",
                "path": str(settings.workflow_template_path),
                "comfyui_url": settings.comfyui_base_url,
                "comfyui_token": settings.comfyui_bearer_token,
                "output_node_id": settings.output_node_id,
                "enabled": True,
            }
        ],
        "comfyui_url": settings.comfyui_base_url,
        "comfyui_token": settings.comfyui_bearer_token,
        "output_node_id": settings.output_node_id,
        "context_ir_enabled": False,
        "config_json": {},
    }


def _requested_model(value: VideoRequest, profile: dict, settings: Settings) -> str:
    model = (value.model or profile.get("id") or settings.default_model).strip()
    aliases = {
        "minimaxh3-local-context-lr": "minimaxh3-local-context-ir",
        "minimmaxh3-local-context-lr": "minimaxh3-local-context-ir",
    }
    model = aliases.get(model, model)
    if (
        model == "minimax-h3-easy-unified-v1"
        and str(profile.get("id")) != "minimax-h3-easy-unified-v1"
    ):
        model = "minimaxh3"
    if model != str(profile.get("id")):
        raise ValueError(f"模型配置不匹配：{model}")
    return model


def _video_prompt(value: VideoRequest, profile: dict) -> str:
    prompt = value.prompt.strip()
    if not prompt:
        profile_cfg = (
            profile.get("config_json")
            if isinstance(profile.get("config_json"), dict)
            else {}
        )
        prompt = str(profile_cfg.get("default_prompt") or "").strip()
    if not prompt:
        raise ValueError("提示词不能为空")
    return prompt


def _video_seconds(value: VideoRequest) -> int:
    if value.watermark is True:
        raise ValueError("当前 ComfyUI H3 执行图不提供水印选项")
    if (
        value.duration is not None
        and value.seconds is not None
        and abs(value.duration - value.seconds) > 0.001
    ):
        raise ValueError("duration 与 seconds 同时提供时必须相同")
    seconds = normalize_seconds(
        value.duration if value.duration is not None else value.seconds
    )
    return seconds


def _video_dimensions(value: VideoRequest, profile: dict) -> dict:
    caps = model_capabilities(profile)
    concrete_ratios = [r for r in caps["ratios"] if r != "auto"]
    fallback_ratio = (
        "16:9"
        if "16:9" in concrete_ratios
        else (concrete_ratios[0] if concrete_ratios else "16:9")
    )
    ratio = normalize_ratio(value.ratio)
    resolution, _, width, height = resolve_dimensions(
        value.resolution,
        ratio,
        value.width,
        value.height,
        fallback_ratio=fallback_ratio,
    )
    requested_ratio = None if resolution == "custom" else ratio
    return {
        "ratio": ratio,
        "requested_ratio": requested_ratio,
        "ratio_resolved": requested_ratio != "auto",
        "fallback_ratio": fallback_ratio,
        "resolution": resolution,
        "width": width,
        "height": height,
    }


def _validate_frame_mode(
    normalized_mode_name: str, first_frame, last_frame, audios: list, videos: list
) -> None:
    if audios or videos:
        raise ValueError("首尾帧模式不能传入参考视频或参考音频")
    if normalized_mode_name == "startendrequired" and (
        first_frame is None or last_frame is None
    ):
        raise ValueError("首尾帧必填模式需要同时提供 firstFrame 和 lastFrame")
    if normalized_mode_name == "endframeoptional" and first_frame is None:
        raise ValueError("尾帧可选模式至少需要 firstFrame")
    if normalized_mode_name == "startframeoptional" and last_frame is None:
        raise ValueError("首帧可选模式至少需要 lastFrame")


def _validate_simple_mode(
    normalized_mode_name: str, images: list, videos: list, audios: list
) -> None:
    if normalized_mode_name == "text" and (images or videos or audios):
        raise ValueError("文生视频模式不能传入参考素材")
    if normalized_mode_name == "singleimage" and len(images) != 1:
        raise ValueError("单图模式需要且只能提供一张图片")
    if videos or audios:
        raise ValueError("图生视频模式不能传入参考视频或参考音频")


def _frame_input(first_frame, last_frame) -> tuple[str, list, str]:
    images = [frame for frame in (first_frame, last_frame) if frame is not None]
    role = "last" if last_frame is not None and first_frame is None else "first"
    return "image", images, role


def _video_input_mode(
    value: VideoRequest, videos: list, audios: list
) -> tuple[str, list, str]:
    raw_mode = (
        "reference" if isinstance(value.mode, list) else str(value.mode or "").strip()
    )
    normalized_mode_name = raw_mode.lower()
    first_frame = value.first_frame
    last_frame = value.last_frame
    images = list(value.images or [])

    if normalized_mode_name in {
        "startendrequired",
        "endframeoptional",
        "startframeoptional",
    }:
        _validate_frame_mode(
            normalized_mode_name, first_frame, last_frame, audios, videos
        )
    elif first_frame is not None or last_frame is not None:
        if value.images or videos or audios:
            raise ValueError("显式首尾帧不能与 images、videos 或 audios 混合传入")
    elif normalized_mode_name in {"text", "singleimage"}:
        _validate_simple_mode(normalized_mode_name, images, videos, audios)
        return "image", images, "first"
    else:
        mode_for_counts = value.mode if normalized_mode_name else None
        normalized_mode_name = normalize_generation_mode(
            mode_for_counts,
            {"images": images, "videos": videos, "audios": audios},
        )
        return normalized_mode_name, images, "first"
    return _frame_input(first_frame, last_frame)


def _validate_media_limits(
    normalized_mode_name: str, images: list, videos: list, audios: list
) -> None:
    if normalized_mode_name == "image":
        if len(images) > 2:
            raise ValueError("首尾帧模式最多支持 2 张图片")
        if videos or audios:
            raise ValueError("首尾帧模式不能传入参考视频或参考音频")
    elif len(images) > 9 or len(videos) > 3 or len(audios) > 3:
        raise ValueError("参考模式最多支持 9 张参考图、3 个参考视频和 3 段参考音频")


def _selection_mode(normalized_mode_name: str, images: list, keyframe_role: str) -> str:
    selection_mode = (
        "reference"
        if normalized_mode_name == "reference"
        else (
            "first_last"
            if len(images) == 2
            else "last"
            if images and keyframe_role == "last"
            else "first"
            if images
            else "text"
        )
    )
    return selection_mode


def _sampling_options(value: VideoRequest, settings: Settings) -> dict:
    seed_value = value.seed if value.seed is not None else value.other.get("seed")
    seed = normalize_seed(
        seed_value if seed_value is not None else secrets.randbelow(2**53)
    )
    acceleration = (
        value.acceleration
        or value.sampling_profile
        or value.other.get("acceleration")
        or settings.default_acceleration
    )
    ref_image_size = str(value.other.get("ref_image_size") or "match").strip().lower()
    if ref_image_size not in {"match", "1k", "1.5k", "2k", "original"}:
        raise ValueError("ref_image_size 只支持 match、1k、1.5k、2k、original")
    return {
        "seed": seed,
        "acceleration": str(acceleration),
        "sampling_profile": str(acceleration),
        "ref_image_size": ref_image_size,
    }


def _enabled_workflow(workflows: list, requested_workflow_id: str | None) -> dict:
    if not requested_workflow_id:
        return next(item for item in workflows if item["enabled"])
    selected_workflow = next(
        (item for item in workflows if item["id"] == requested_workflow_id), None
    )
    if selected_workflow is None:
        raise ValueError(f"工作流不存在：{requested_workflow_id}")
    if not selected_workflow["enabled"]:
        raise ValueError(f"工作流已停用：{requested_workflow_id}")
    return selected_workflow


def _requested_workflow(value: VideoRequest, profile: dict, settings: Settings) -> dict:
    workflows = _workflow_items(profile, settings)
    requested_workflow_id = value.workflow_id
    selected_workflow = _enabled_workflow(workflows, requested_workflow_id)
    if profile.get("plans"):
        return {"workflows": workflows, "workflow_id": selected_workflow["id"]}
    return {
        "workflow_id": selected_workflow["id"],
        "workflows": workflows,
        "workflow_template_path": selected_workflow["path"],
        "workflow_api_json": selected_workflow.get("api_json", ""),
        "workflow_input_bindings": selected_workflow.get("input_bindings", []),
        "comfyui_instance_id": selected_workflow.get("comfyui_instance_id"),
        "comfyui_instance_name": selected_workflow.get("comfyui_instance_name"),
        "comfyui_url": selected_workflow["comfyui_url"],
        "comfyui_token": selected_workflow["comfyui_token"],
        "comfyui_auth_mode": selected_workflow.get("comfyui_auth_mode", "bearer"),
        "comfyui_auth_username": selected_workflow.get(
            "comfyui_auth_username", "comfyui"
        ),
        "comfyui_proxy_url": selected_workflow.get("comfyui_proxy_url", ""),
        "comfyui_tls_verify": bool(selected_workflow.get("comfyui_tls_verify", True)),
        "output_node_id": selected_workflow["output_node_id"],
    }


def normalize_video_request(
    value: VideoRequest,
    settings: Settings,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    profile = profile or _default_profile(settings)
    model = _requested_model(value, profile, settings)
    prompt = _video_prompt(value, profile)
    seconds = _video_seconds(value)
    dimensions = _video_dimensions(value, profile)
    videos = list(value.videos or [])
    audios = list(value.audios or [])
    normalized_mode_name, images, keyframe_role = _video_input_mode(
        value, videos, audios
    )
    _validate_media_limits(normalized_mode_name, images, videos, audios)
    selection_mode = _selection_mode(normalized_mode_name, images, keyframe_role)
    validate_selection(
        value,
        profile,
        mode=selection_mode,
        seconds=seconds,
        ratio=dimensions["ratio"],
        resolution=dimensions["resolution"],
        image_count=len(images),
        video_count=len(videos),
        audio_count=len(audios),
    )
    sampling = _sampling_options(value, settings)
    workflow = _requested_workflow(value, profile, settings)
    config = (
        profile.get("config_json")
        if isinstance(profile.get("config_json"), dict)
        else {}
    )
    return {
        "model": model,
        "model_profile_id": model,
        "prompt": prompt,
        "original_prompt": prompt,
        "seconds": seconds,
        "duration": seconds,
        "mode": normalized_mode_name,
        "keyframe_role": keyframe_role,
        "generation_mode": selection_mode,
        **dimensions,
        **sampling,
        "refresh_media_understanding": bool(value.refresh_media_understanding),
        "images": images,
        "videos": videos,
        "audios": audios,
        "first_frame": value.first_frame,
        "last_frame": value.last_frame,
        "referenceOrder": list(value.reference_order or []),
        "generate_audio": value.generate_audio
        if value.generate_audio is not None
        else True,
        **workflow,
        "profile_config": config,
        "context_ir_enabled": bool(profile.get("context_ir_enabled")),
        "ir_provider_id": profile.get("ir_provider_id"),
        "other": dict(value.other),
    }

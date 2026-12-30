from __future__ import annotations

import math
from copy import deepcopy
from typing import Any

from pydantic import TypeAdapter, ValidationError

from comfyui2api.schemas.common import ModelId
from comfyui2api.workflows.aspect_ratio import RESOLUTION_MEGAPIXELS
from comfyui2api.workflows.aspect_ratio import STANDARD_ASPECT_RATIOS as ASPECT_RATIOS
from comfyui2api.workflows.builder import DEFAULT_VIDEO_RESOLUTIONS

# These are capabilities of the existing H3 adapter, not browser assumptions.
MODES = [
    {
        "id": "text",
        "label": "文本生成",
        "request_mode": "text",
        "images": 0,
        "videos": 0,
        "audios": 0,
        "first_frame": False,
        "last_frame": False,
    },
    {
        "id": "first",
        "label": "首帧生成",
        "request_mode": "endFrameOptional",
        "images": 1,
        "videos": 0,
        "audios": 0,
        "first_frame": True,
        "last_frame": False,
    },
    {
        "id": "last",
        "label": "尾帧生成",
        "request_mode": "startFrameOptional",
        "images": 1,
        "videos": 0,
        "audios": 0,
        "first_frame": False,
        "last_frame": True,
    },
    {
        "id": "first_last",
        "label": "首尾帧生成",
        "request_mode": "startEndRequired",
        "images": 2,
        "videos": 0,
        "audios": 0,
        "first_frame": True,
        "last_frame": True,
    },
    {
        "id": "reference",
        "label": "全能参考",
        "request_mode": "reference",
        "images": 9,
        "videos": 3,
        "audios": 3,
        "first_frame": False,
        "last_frame": False,
        "requires_visual": True,
    },
]

VIDEO_MODEL_ROLES = {"video_generation", "video_upscale"}


def _with_auto_ratio(ratios: Any) -> list[str]:
    if not isinstance(ratios, list) or not ratios:
        return []
    return ["auto", *[r for r in ratios if r != "auto"]]


def _apply_reference_overrides(
    item: dict[str, Any], configured: dict[str, Any]
) -> None:
    for field, key in (
        ("images", "max_images"),
        ("videos", "max_videos"),
        ("audios", "max_audios"),
    ):
        if key in configured:
            item[field] = int(configured[key])
    if "requires_visual" in configured:
        item["requires_visual"] = bool(configured["requires_visual"])


def _video_modes(
    mode_ids: list[str], *, role: str, configured: dict[str, Any]
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for raw in MODES:
        if raw["id"] not in mode_ids:
            continue
        item = deepcopy(raw)
        if item["id"] == "reference":
            if role == "video_upscale":
                item["label"] = "视频超分"
                item["images"] = int(configured.get("max_images", 0))
                item["videos"] = int(configured.get("max_videos", 1))
                item["audios"] = int(configured.get("max_audios", 0))
            else:
                _apply_reference_overrides(item, configured)
        result.append(item)
    return result


def _video_duration(config: dict, configured: dict, is_upscale: bool) -> dict:
    max_input_duration = config.get("max_input_duration")
    default_upscale_max = 6
    if (
        isinstance(max_input_duration, (int, float))
        and not isinstance(max_input_duration, bool)
        and max_input_duration > 0
    ):
        default_upscale_max = max(1, min(15, int(math.ceil(float(max_input_duration)))))
    duration = configured.get("duration") or (
        {"min": 1, "max": default_upscale_max, "step": 1}
        if is_upscale
        else {"min": 1, "max": 15, "step": 1}
    )
    return duration


def _has_audio_toggle(profile: dict) -> bool:
    bindings = [
        b
        for w in (profile.get("workflows") or profile.get("workflows_json") or [])
        if isinstance(w, dict) and w.get("enabled", True)
        for b in w.get("input_bindings", [])
    ]
    audio_toggle = any(b.get("key") == "generate_audio" for b in bindings)
    return audio_toggle


def _default_video_ratio(ratios: list[str], is_upscale: bool) -> str:
    if is_upscale and "auto" in ratios:
        return "auto"
    if "16:9" in ratios:
        return "16:9"
    return next((r for r in ratios if r != "auto"), ratios[0] if ratios else "16:9")


def model_capabilities(profile: dict[str, Any]) -> dict[str, Any]:
    config = profile.get("config_json") or {}
    if config.get("media_type") == "image":
        return image_capabilities(config)
    role = str(config.get("role") or "").strip().lower()
    is_upscale = role == "video_upscale"
    configured = config.get("generation") or {}
    mode_ids = configured.get(
        "modes", ["reference"] if is_upscale else [m["id"] for m in MODES]
    )
    duration = _video_duration(config, configured, is_upscale)
    ratios = _with_auto_ratio(configured.get("ratios", list(ASPECT_RATIOS)))
    resolutions = configured.get(
        "resolutions",
        ["2K", "custom"] if is_upscale else [*DEFAULT_VIDEO_RESOLUTIONS, "custom"],
    )
    audio_toggle = _has_audio_toggle(profile)
    defaults = configured.get("defaults") or {}
    default_ratio = _default_video_ratio(ratios, is_upscale)
    default_duration = (
        min(duration["max"], max(duration["min"], 5)) if is_upscale else duration["min"]
    )
    audio_description = (
        "可切换音频输出"
        if audio_toggle
        else ("默认保留输入视频原始音轨" if is_upscale else "当前工作流固定生成音频")
    )
    return {
        "modes": _video_modes(mode_ids, role=role, configured=configured),
        "ratios": ratios,
        "resolutions": resolutions,
        "duration": duration,
        "audio": {
            "supported": True,
            "toggle": audio_toggle,
            "default": True,
            "description": audio_description,
        },
        "defaults": {
            "mode": defaults.get("mode", mode_ids[0]),
            "ratio": defaults.get("ratio", default_ratio),
            "resolution": defaults.get("resolution", resolutions[0]),
            "duration": defaults.get("duration", default_duration),
        },
        "custom_dimensions": {"min": 32, "max": 4096, "step": 32},
    }


_MODEL_ID = TypeAdapter(ModelId)


def validate_model_identity(key: str, config: dict[str, Any]) -> None:
    if ":ir:" in key:
        raise ValueError("模型 ID 不能包含保留的 :ir: 标识")
    try:
        _MODEL_ID.validate_python(key)
    except ValidationError as exc:
        raise ValueError(
            "模型 ID 不符合公开接口规范，须以字母或数字开头，最多 120 个字符"
        ) from exc
    if not isinstance(config, dict) or config.get("media_type", "video") not in (
        "image",
        "video",
    ):
        raise ValueError("media_type 只支持 image 或 video")


def validate_model_config(key: str, config: dict[str, Any]) -> None:
    validate_model_identity(key, config)
    validate_generation_config(config)


def _validate_video_role(config: dict) -> None:
    role = config.get("role")
    if role not in (None, "") and (
        not isinstance(role, str) or role.strip().lower() not in VIDEO_MODEL_ROLES
    ):
        raise ValueError("视频模型 role 仅支持 video_generation 或 video_upscale")
    max_input_duration = config.get("max_input_duration")
    if max_input_duration is not None:
        if (
            isinstance(max_input_duration, bool)
            or not isinstance(max_input_duration, (int, float))
            or not 0 < float(max_input_duration) <= 600
        ):
            raise ValueError("max_input_duration 必须是 0 到 600 之间的正数秒")


def _validate_chunk_settings(config: dict) -> None:
    auto_chunk = config.get("auto_chunk")
    if auto_chunk is not None and not isinstance(auto_chunk, bool):
        raise ValueError("auto_chunk 必须是布尔值")
    chunk_duration = config.get("chunk_duration")
    if chunk_duration is not None:
        if (
            isinstance(chunk_duration, bool)
            or not isinstance(chunk_duration, (int, float))
            or not 2.0 <= float(chunk_duration) <= 15.0
        ):
            raise ValueError("chunk_duration 必须是 2 到 15 之间的数字（秒）")
    chunk_overlap = config.get("chunk_overlap")
    if chunk_overlap is not None:
        effective_window = float(chunk_duration) if chunk_duration is not None else 5.0
        if (
            isinstance(chunk_overlap, bool)
            or not isinstance(chunk_overlap, (int, float))
            or not 0.0 <= float(chunk_overlap) < effective_window / 2.0
        ):
            raise ValueError("chunk_overlap 必须大于等于 0 且小于单段时长的一半")


def _validate_video_flags(config: dict) -> None:
    ensure_audio_track = config.get("ensure_audio_track")
    if ensure_audio_track is not None and not isinstance(ensure_audio_track, bool):
        raise ValueError("ensure_audio_track 必须是布尔值")
    default_context_ir = config.get("default_context_ir")
    if default_context_ir is not None and not isinstance(default_context_ir, bool):
        raise ValueError("default_context_ir 必须是布尔值")
    default_prompt = config.get("default_prompt")
    if default_prompt is not None and not isinstance(default_prompt, str):
        raise ValueError("default_prompt 必须是字符串")


def _validate_video_choices(value: dict) -> None:
    allowed = {
        "modes": {m["id"] for m in MODES},
        "ratios": {"auto", *ASPECT_RATIOS},
        "resolutions": {*RESOLUTION_MEGAPIXELS, "custom"},
    }
    for key, choices in allowed.items():
        items = value.get(key)
        if items is not None and (
            not isinstance(items, list)
            or not items
            or any(not isinstance(x, str) or x not in choices for x in items)
        ):
            raise ValueError(f"generation.{key} 必须是支持的非空选项列表")


def _validate_reference_limits(value: dict) -> None:
    _validate_requires_visual(value)
    for count_key, upper in (("max_images", 9), ("max_videos", 3), ("max_audios", 3)):
        raw_count = value.get(count_key)
        if raw_count is not None and (
            type(raw_count) is not int or not 0 <= raw_count <= upper
        ):
            raise ValueError(f"generation.{count_key} 必须是 0–{upper} 之间的整数")


def _validate_duration(value: dict) -> dict:
    duration = value.get("duration", {"min": 1, "max": 15, "step": 1})
    if not isinstance(duration, dict) or any(
        type(duration.get(k)) is not int for k in ("min", "max", "step")
    ):
        raise ValueError("时长范围必须包含整数 min、max、step")
    if not 1 <= duration["min"] <= duration["max"] <= 15 or duration["step"] < 1:
        raise ValueError("当前视频适配器的时长范围为 1–15 秒，步长至少为 1")
    return duration


def _validate_video_defaults(config: dict, duration: dict) -> None:
    caps = model_capabilities({"config_json": config})
    defaults = caps["defaults"]
    if (
        defaults["mode"] not in [m["id"] for m in caps["modes"]]
        or defaults["ratio"] not in caps["ratios"]
        or defaults["resolution"] not in caps["resolutions"]
    ):
        raise ValueError("默认生成参数必须属于已配置的选项")
    t = defaults["duration"]
    if (
        not isinstance(t, (int, float))
        or not duration["min"] <= t <= duration["max"]
        or (t - duration["min"]) % duration["step"]
    ):
        raise ValueError("默认时长不在配置范围内")


def validate_generation_config(config: dict[str, Any]) -> None:
    if config.get("media_type") == "image":
        validate_image_config(config)
        return
    _validate_video_role(config)
    _validate_chunk_settings(config)
    _validate_video_flags(config)
    value = config.get("generation")
    if value is None:
        return
    if not isinstance(value, dict):
        raise ValueError("generation 必须是对象")
    _validate_video_choices(value)
    _validate_reference_limits(value)
    duration = _validate_duration(value)
    _validate_video_defaults(config, duration)


def _validate_requires_visual(value: dict[str, Any]) -> None:
    if "requires_visual" in value and not isinstance(value["requires_visual"], bool):
        raise ValueError("generation.requires_visual 必须是布尔值")


def _check_reference_presence(
    mode: str,
    mode_cap: dict[str, Any],
    images: int | None,
    videos: int | None,
    audios: int | None,
) -> None:
    if images is None and videos is None and audios is None:
        return
    vis = (images or 0) + (videos or 0)
    if mode == "reference" and vis + (audios or 0) == 0:
        raise ValueError("参考模式至少需要提供一个参考素材")
    if mode_cap.get("requires_visual") and vis == 0:
        msg = (
            "该视频超分模型需要提供一个输入视频"
            if mode_cap["images"] == 0 and mode_cap["videos"] > 0
            else "参考模式至少需要一张参考图或一个参考视频"
        )
        raise ValueError(msg)


def _check_reference_counts(
    mode: str,
    mode_cap: dict,
    image_count: int | None,
    video_count: int | None,
    audio_count: int | None,
) -> None:
    if image_count is not None and image_count > mode_cap["images"]:
        raise ValueError(
            "该视频模型当前模式不支持参考图片"
            if mode_cap["images"] == 0
            else f"该视频模型当前模式最多支持 {mode_cap['images']} 张参考图片"
        )
    if video_count is not None and video_count > mode_cap["videos"]:
        raise ValueError(
            "该视频模型当前模式不支持参考视频"
            if mode_cap["videos"] == 0
            else f"该视频模型当前模式最多支持 {mode_cap['videos']} 个参考视频"
        )
    if audio_count is not None and audio_count > mode_cap["audios"]:
        raise ValueError(
            "该视频模型当前模式不支持参考音频"
            if mode_cap["audios"] == 0
            else f"该视频模型当前模式最多支持 {mode_cap['audios']} 段参考音频"
        )
    _check_reference_presence(mode, mode_cap, image_count, video_count, audio_count)


def validate_selection(
    value: Any,
    profile: dict[str, Any],
    *,
    mode: str,
    seconds: int,
    ratio: str,
    resolution: str,
    image_count: int | None = None,
    video_count: int | None = None,
    audio_count: int | None = None,
) -> None:
    caps = model_capabilities(profile)
    mode_cap = next((m for m in caps["modes"] if m["id"] == mode), None)
    if mode_cap is None:
        raise ValueError("该视频模型未启用此生成模式")
    if ratio not in caps["ratios"] or resolution not in caps["resolutions"]:
        raise ValueError("比例或分辨率不在该视频模型的配置范围内")
    d = caps["duration"]
    if not d["min"] <= seconds <= d["max"] or (seconds - d["min"]) % d["step"]:
        raise ValueError("时长不在该视频模型的配置范围内")
    if value.generate_audio is False and not caps["audio"]["toggle"]:
        raise ValueError("当前 MiniMax H3 执行图固定保留视频音频输出，暂不支持关闭音频")
    _check_reference_counts(mode, mode_cap, image_count, video_count, audio_count)


def image_capabilities(config: dict) -> dict:
    g = config.get("generation") or {}
    max_images = int(g.get("max_images", 0))
    mode_ids = g.get("modes", ["text", "reference"] if max_images else ["text"])
    resolutions = g.get("resolutions", ["1MP", "custom"])
    ratios = _with_auto_ratio(
        g.get("ratios", ["auto", "1:1", "16:9", "9:16", "4:3", "3:4"])
    )
    concrete_ratios = [r for r in ratios if r != "auto"]
    d = g.get("defaults") or {}
    default_ratio = (
        concrete_ratios[0] if concrete_ratios else (ratios[0] if ratios else "")
    )
    return {
        "modes": [
            {
                "id": m,
                "label": {
                    "text": "文本生成",
                    "reference": "参考图生成",
                    "inpaint": "局部重绘",
                }[m],
                "request_mode": m,
                "images": max_images if m != "text" else 0,
                "videos": 0,
                "audios": 0,
                "requires_visual": m != "text",
            }
            for m in mode_ids
        ],
        "ratios": ratios,
        "resolutions": resolutions,
        "duration": {"min": 1, "max": 1, "step": 1},
        "audio": {
            "supported": False,
            "toggle": False,
            "default": False,
            "description": "",
        },
        "max_images": max_images,
        "n": {"min": 1, "max": int(g.get("max_outputs", 4)), "step": 1, "default": 1},
        "negative_prompt": bool(g.get("negative_prompt", False)),
        "mask": bool(g.get("mask", False)),
        "output_formats": g.get("output_formats", ["png", "jpeg", "webp"]),
        "defaults": {
            "mode": d.get("mode", mode_ids[0]),
            "ratio": d.get("ratio", default_ratio),
            "resolution": d.get("resolution", resolutions[0]),
            "duration": 1,
            "n": 1,
            "output_format": d.get("output_format", "png"),
        },
        "custom_dimensions": g.get(
            "custom_dimensions", {"min": 512, "max": 4096, "step": 16}
        ),
    }


def _validate_image_modes(caps: dict) -> None:
    import re

    if not caps["modes"] or any(
        m["id"] not in {"text", "reference", "inpaint"} for m in caps["modes"]
    ):
        raise ValueError("图片模式无效")
    if not caps["ratios"] or any(
        r != "auto" and not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", r)
        for r in caps["ratios"]
    ):
        raise ValueError("图片比例无效")
    if not caps["resolutions"] or any(
        r != "custom" and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?MP", r)
        for r in caps["resolutions"]
    ):
        raise ValueError("图片分辨率使用面积档位，例如 1MP、4MP、custom")


def _validate_image_limits(caps: dict) -> None:
    if caps["mask"] or "inpaint" in [m["id"] for m in caps["modes"]]:
        raise ValueError("当前图片工作流适配器尚未配置蒙版转换，不能声明局部重绘能力")
    if not 0 <= caps["max_images"] <= 16 or not 1 <= caps["n"]["max"] <= 16:
        raise ValueError("参考图／输出数量超出 0–16／1–16 范围")
    if "reference" in [m["id"] for m in caps["modes"]] and not caps["max_images"]:
        raise ValueError("参考图模式需要设置参考图数量")
    if not caps["output_formats"] or set(caps["output_formats"]) - {
        "png",
        "jpeg",
        "webp",
    }:
        raise ValueError("输出格式只支持 png、jpeg、webp")


def validate_image_config(config: dict) -> None:
    caps = image_capabilities(config)
    _validate_image_modes(caps)
    _validate_image_limits(caps)
    for k, choices in (
        ("mode", [m["id"] for m in caps["modes"]]),
        ("ratio", caps["ratios"]),
        ("resolution", caps["resolutions"]),
        ("output_format", caps["output_formats"]),
    ):
        if caps["defaults"][k] not in choices:
            raise ValueError("默认选项不在声明的图片能力中：" + k)
    dim = caps["custom_dimensions"]
    if (
        any(type(dim.get(k)) is not int for k in ("min", "max", "step"))
        or not 16 <= dim["min"] <= dim["max"] <= 16384
        or dim["step"] < 1
    ):
        raise ValueError("图片尺寸范围无效")

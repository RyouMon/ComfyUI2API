from __future__ import annotations

from copy import deepcopy
from typing import Any

from .workflow import ASPECT_RATIOS, RESOLUTION_MEGAPIXELS

# These are capabilities of the existing H3 adapter, not browser assumptions.
MODES = [
    {"id": "text", "label": "文本生成", "request_mode": "text", "images": 0, "videos": 0, "audios": 0, "first_frame": False, "last_frame": False},
    {"id": "first", "label": "首帧生成", "request_mode": "endFrameOptional", "images": 1, "videos": 0, "audios": 0, "first_frame": True, "last_frame": False},
    {"id": "last", "label": "尾帧生成", "request_mode": "startFrameOptional", "images": 1, "videos": 0, "audios": 0, "first_frame": False, "last_frame": True},
    {"id": "first_last", "label": "首尾帧生成", "request_mode": "startEndRequired", "images": 2, "videos": 0, "audios": 0, "first_frame": True, "last_frame": True},
    {"id": "reference", "label": "全能参考", "request_mode": "reference", "images": 9, "videos": 3, "audios": 3, "first_frame": False, "last_frame": False, "requires_visual": True},
]


def model_capabilities(profile: dict[str, Any]) -> dict[str, Any]:
    config = profile.get("config_json") or {}
    configured = config.get("generation") or {}
    mode_ids = configured.get("modes", [m["id"] for m in MODES])
    duration = configured.get("duration") or {"min": 1, "max": 15, "step": 1}
    ratios = configured.get("ratios", list(ASPECT_RATIOS))
    resolutions = configured.get("resolutions", [*RESOLUTION_MEGAPIXELS, "custom"])
    bindings = [b for w in (profile.get("workflows") or profile.get("workflows_json") or [])
                if isinstance(w, dict) and w.get("enabled", True) for b in w.get("input_bindings", [])]
    audio_toggle = any(b.get("key") == "generate_audio" for b in bindings)
    defaults = configured.get("defaults") or {}
    return {
        "modes": [deepcopy(m) for m in MODES if m["id"] in mode_ids],
        "ratios": ratios, "resolutions": resolutions, "duration": duration,
        "audio": {"supported": True, "toggle": audio_toggle, "default": True,
                  "description": "可切换音频输出" if audio_toggle else "当前工作流固定生成音频"},
        "defaults": {"mode": defaults.get("mode", mode_ids[0]),
                     "ratio": defaults.get("ratio", "16:9" if "16:9" in ratios else ratios[0]),
                     "resolution": defaults.get("resolution", resolutions[0]),
                     "duration": defaults.get("duration", duration["min"])},
        "custom_dimensions": {"min": 32, "max": 4096, "step": 32},
    }


def validate_generation_config(config: dict[str, Any]) -> None:
    value = config.get("generation")
    if value is None:
        return
    if not isinstance(value, dict):
        raise ValueError("generation 必须是对象")
    allowed = {"modes": {m["id"] for m in MODES}, "ratios": set(ASPECT_RATIOS),
               "resolutions": {*RESOLUTION_MEGAPIXELS, "custom"}}
    for key, choices in allowed.items():
        items = value.get(key)
        if items is not None and (not isinstance(items, list) or not items or any(not isinstance(x, str) or x not in choices for x in items)):
            raise ValueError(f"generation.{key} 必须是支持的非空选项列表")
    duration = value.get("duration", {"min": 1, "max": 15, "step": 1})
    if not isinstance(duration, dict) or any(type(duration.get(k)) is not int for k in ("min", "max", "step")):
        raise ValueError("时长范围必须包含整数 min、max、step")
    if not 1 <= duration["min"] <= duration["max"] <= 15 or duration["step"] < 1:
        raise ValueError("当前视频适配器的时长范围为 1–15 秒，步长至少为 1")
    caps = model_capabilities({"config_json": config})
    defaults = caps["defaults"]
    if defaults["mode"] not in [m["id"] for m in caps["modes"]] or defaults["ratio"] not in caps["ratios"] or defaults["resolution"] not in caps["resolutions"]:
        raise ValueError("默认生成参数必须属于已配置的选项")
    t = defaults["duration"]
    if not isinstance(t, (int, float)) or not duration["min"] <= t <= duration["max"] or (t - duration["min"]) % duration["step"]:
        raise ValueError("默认时长不在配置范围内")


def validate_selection(value: Any, profile: dict[str, Any], *, mode: str, seconds: int, ratio: str, resolution: str) -> None:
    caps = model_capabilities(profile)
    if mode not in [m["id"] for m in caps["modes"]]:
        raise ValueError("该视频模型未启用此生成模式")
    if ratio not in caps["ratios"] or resolution not in caps["resolutions"]:
        raise ValueError("比例或分辨率不在该视频模型的配置范围内")
    d = caps["duration"]
    if not d["min"] <= seconds <= d["max"] or (seconds - d["min"]) % d["step"]:
        raise ValueError("时长不在该视频模型的配置范围内")
    if value.generate_audio is False and not caps["audio"]["toggle"]:
        raise ValueError("当前 MiniMax H3 执行图固定保留视频音频输出，暂不支持关闭音频")

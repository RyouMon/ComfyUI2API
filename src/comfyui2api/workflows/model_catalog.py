"""Model descriptions shared by REST, MCP and the Toonflow export."""

from __future__ import annotations

from typing import Any

from comfyui2api.core.config import Settings
from comfyui2api.core.tela import upscale_parameter
from comfyui2api.workflows.capabilities import model_capabilities
from comfyui2api.workflows.normalization import workflow_summaries
from comfyui2api.workflows.variants import context_ir_enabled

_MODE_NAMES = {
    "first": "first_frame",
    "last": "last_frame",
    "first_last": "first_last_frame",
}


def _video_capabilities(caps: dict, modes: list[dict], settings: Settings) -> None:
    reference = next((mode for mode in modes if mode["id"] == "reference"), None)
    caps["duration"] = {**caps["duration"], "default": caps["defaults"]["duration"]}
    caps.update(
        max_reference_images=reference["images"] if reference is not None else 9,
        max_reference_videos=reference["videos"] if reference is not None else 3,
        max_reference_audios=reference["audios"] if reference is not None else 3,
        sampling_profiles=["h3-larry6", "h3-native25"],
        ref_image_sizes=["match", "1k", "1.5k", "2k", "original"],
    )
    caps["defaults"].update(
        sampling_profile=settings.default_acceleration,
        ref_image_size="match",
    )


def _public_capabilities(profile: dict, settings: Settings, kind: str) -> dict:
    caps = model_capabilities(profile)
    dim = caps.pop("custom_dimensions")
    caps["dimensions"] = {
        "custom": "custom" in caps["resolutions"],
        "width": {**dim, "default": max(1024, dim["min"])},
        "height": {**dim, "default": max(1024, dim["min"])},
    }
    modes = caps["modes"]
    caps["modes"] = [_MODE_NAMES.get(m["id"], m["id"]) for m in modes]
    default = caps["defaults"]["mode"]
    caps["defaults"]["mode"] = _MODE_NAMES.get(default, default)
    if kind == "image":
        caps.pop("duration", None)
        caps["defaults"].pop("duration", None)
    else:
        _video_capabilities(caps, modes, settings)
        if profile.get("plans"):
            plan = profile["plans"][0]
            caps["sampling_profiles"] = list(plan["sampling_profiles"])
            caps["defaults"]["sampling_profile"] = plan["default_sampling_profile"]
            caps["ref_image_sizes"] = ["match"] if "reference" in caps["modes"] else []
            if not caps["ref_image_sizes"]:
                caps["defaults"].pop("ref_image_size", None)
                caps.update(max_reference_images=0, max_reference_videos=0, max_reference_audios=0)
    return caps


def _ir_capability(profile: dict, option: dict | None) -> dict:
    enabled = context_ir_enabled(profile)
    provider_id = execution = None
    if enabled:
        provider_id = (
            (option or {}).get("provider_id")
            or (option or {}).get("id")
            or profile.get("ir_provider_id")
        )
        execution = "local" if str(provider_id or "").startswith("local") else "online"
    return {
        "enabled": enabled,
        "execution": execution,
        "visual_understanding": enabled,
        "audio_understanding": False,
        "provider_id": provider_id,
        "provider_name": option["name"] if enabled and option else None,
        "llm_model": option["model"] if enabled and option else None,
    }


def parameter_schema(profile: dict) -> dict:
    plans = profile.get("plans")
    if plans:
        properties = upscale_parameter(plans[0])
    else:
        configured = (profile.get("config_json") or {}).get("parameters_schema")
        if configured:
            return configured
        properties = {}
    return {"type": "object", "properties": properties, "additionalProperties": False}


def public_model(
    profile: dict, settings: Settings, option: dict | None = None
) -> dict[str, Any]:
    config = profile.get("config_json") or {}
    kind = config.get("media_type", "video")
    return {
        "id": option["api_model_id"] if option else profile["id"],
        "base_model_id": profile["id"],
        "name": profile["name"] + (" · " + option["name"] if option else ""),
        "description": profile.get("description", ""),
        "type": kind,
        "context_ir": _ir_capability(profile, option),
        "workflows": [
            {"id": w["id"], "name": w["name"], "description": w.get("description", "")}
            for w in workflow_summaries(profile, settings)
            if w.get("enabled", True)
        ],
        "parameters_schema": parameter_schema(profile),
        "capabilities": _public_capabilities(profile, settings, kind),
    }

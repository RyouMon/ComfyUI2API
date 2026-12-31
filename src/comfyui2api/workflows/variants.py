"""Stable public variants; configured generation models stay independent of LLM choices."""

from __future__ import annotations

import copy
import hashlib
import re

from comfyui2api.core.providers import provider_ids
from comfyui2api.workflows.capabilities import validate_model_identity

_UNSAFE_VARIANT_CHARS = re.compile(r"[^A-Za-z0-9._:-]+")


def _provider_model_name(item) -> tuple[str, str]:
    if isinstance(item, str):
        model, name = item.strip(), item.strip()
    elif isinstance(item, dict):
        model = str(item.get("model") or item.get("id") or "").strip()
        name = str(item.get("name") or model).strip() or model
    else:
        return "", ""
    return model, name


def _apply_token_limits(item, normalized: dict) -> None:
    for key in ("max_tokens", "context_length"):
        value = item.get(key) if isinstance(item, dict) else None
        if isinstance(value, bool):
            continue
        try:
            value = int(value) if value not in (None, "") else None
        except (TypeError, ValueError, OverflowError):
            value = None
        if value is not None and value > 0:
            normalized[key] = value


def provider_models(provider):
    """Return the configured API model directory for one provider."""
    values = provider.get("models")
    if not values:
        config = (
            provider.get("config_json")
            if isinstance(provider.get("config_json"), dict)
            else {}
        )
        values = config.get("models")
    result = []
    seen = set()
    for item in values or []:
        model, name = _provider_model_name(item)
        if model and model not in seen:
            normalized = {"model": model, "name": name}
            _apply_token_limits(item, normalized)
            result.append(normalized)
            seen.add(model)
    if not result and str(provider.get("model") or "").strip():
        model = str(provider["model"]).strip()
        result.append({"model": model, "name": model})
    return result


def variant_id(model_id, provider_id, provider_model=None):
    full = f"{model_id}:ir:{provider_id}" + (
        f":{provider_model}" if provider_model else ""
    )
    sanitized = _UNSAFE_VARIANT_CHARS.sub("-", full).lstrip("._:-")
    if not sanitized or not sanitized[0].isalnum():
        sanitized = "m-" + sanitized
    if sanitized == full and len(full) <= 120:
        return full
    digest = hashlib.sha256(full.encode("utf-8")).hexdigest()[:12]
    prefix = sanitized[:107].rstrip("-._:") or "model"
    return f"{prefix}-{digest}"


def _provider_options(pid, profile, provider) -> list:
    options = []
    models = provider_models(provider)
    for index, item in enumerate(models):
        options.append(
            {
                "id": pid if index == 0 else f"{pid}:{item['model']}",
                "provider_id": pid,
                "name": provider["name"]
                + (f" · {item['name']}" if len(models) > 1 else ""),
                "model": item["model"],
                "api_model_id": variant_id(
                    profile["id"], pid, None if index == 0 else item["model"]
                ),
            }
        )
    return options


def llm_options(profile, providers):
    options = []
    selected_ids = provider_ids(profile)
    if not selected_ids:
        selected_ids = [
            pid for pid, provider in providers.items() if provider.get("enabled")
        ]
    for pid in selected_ids:
        provider = providers.get(pid)
        if not provider or not provider.get("enabled"):
            continue
        options.extend(_provider_options(pid, profile, provider))
    return options


def context_ir_enabled(profile: dict, requested: bool | None = None) -> bool:
    """A request may opt out. Retained provider choices never override the model switch."""
    return bool(profile.get("context_ir_enabled")) and requested is not False


def _available(profile, enabled):
    if profile.get("plans"):
        return [p for p in profile["plans"] if p["backend_id"] in enabled]

    def available(item):
        instance = item.get("comfyui_instance_id") or profile.get("comfyui_instance_id")
        return item.get("enabled", True) and (not instance or instance in enabled)

    return [w for w in profile["workflows"] if available(w)]


def variants(admin):
    enabled = admin.enabled_instance_ids()
    providers = {p["id"]: p for p in admin.list_llm_providers()}
    for profile in admin.list_video_models():
        if not profile.get("enabled") or profile.get("configuration_error"):
            continue
        workflows = _available(profile, enabled)
        if not workflows:
            continue
        profile = {**profile, "workflows": workflows, "workflows_json": workflows}
        if not context_ir_enabled(profile):
            yield profile, None
        else:
            for option in llm_options(profile, providers):
                yield profile, option


def _resolve_stored_model(admin, profile):
    try:
        validate_model_identity(profile["id"], profile["config_json"])
    except ValueError:
        return None, None
    if not context_ir_enabled(profile):
        return profile, None
    providers = {p["id"]: p for p in admin.list_llm_providers() if p.get("enabled")}
    option = next(iter(llm_options(profile, providers)), None)
    if not option:
        return profile, None
    return {
        **profile,
        "ir_provider_id": option.get("provider_id", option["id"]),
        "ir_model": option["model"],
    }, option


def resolve_model(admin, requested_id):
    # Old clients may still submit the stored model ID: pin its first selected LLM.
    profile = admin.get_with_secrets("video_models", requested_id)
    if profile and profile.get("enabled"):
        return _resolve_stored_model(admin, profile)
    for profile, option in variants(admin):
        if option and option["api_model_id"] == requested_id:
            full = admin.get_with_secrets("video_models", profile["id"])
            return {
                **full,
                "ir_provider_id": option.get("provider_id", option["id"]),
                "ir_model": option.get("model"),
            }, option
    return None, None


def ir_snapshot(profile):
    return copy.deepcopy(
        {
            k: profile.get(k)
            for k in (
                "id",
                "name",
                "plans",
                "comfyui_instance_id",
                "comfyui_url",
                "comfyui_token",
                "config_json",
                "context_ir_enabled",
                "ir_provider_id",
                "ir_model",
                "system_prompt_id",
                "workflows_json",
            )
        }
    )

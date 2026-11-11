"""Stable public variants; configured generation models stay independent of LLM choices."""
from __future__ import annotations
import copy
import hashlib
import json


def provider_ids(profile):
    values = profile.get("ir_provider_ids", profile.get("ir_provider_ids_json"))
    if isinstance(values, str):
        values = json.loads(values)
    if values:
        return list(dict.fromkeys(values))
    return [profile["ir_provider_id"]] if profile.get("ir_provider_id") else []


def variant_id(model_id, provider_id):
    full = f"{model_id}:ir:{provider_id}"
    return full if len(full) <= 120 else full[:107] + "-" + hashlib.sha256(full.encode()).hexdigest()[:12]


def llm_options(profile, providers):
    if not profile.get("context_ir_enabled"):
        return []
    return [{"id": pid, "name": providers[pid]["name"], "model": providers[pid]["model"],
             "api_model_id": variant_id(profile["id"], pid)}
            for pid in provider_ids(profile) if pid in providers and providers[pid].get("enabled")]


def variants(admin):
    providers = {p["id"]: p for p in admin.list_llm_providers()}
    for profile in admin.list_video_models():
        if not profile.get("enabled"):
            continue
        if not profile.get("context_ir_enabled"):
            yield profile, None
        else:
            for option in llm_options(profile, providers):
                yield profile, option


def resolve_model(admin, requested_id):
    # Old clients may still submit the stored model ID: pin its first selected LLM.
    profile = admin.get_with_secrets("video_models", requested_id)
    if profile and profile.get("enabled"):
        if not profile.get("context_ir_enabled"):
            return profile, None
        ids = provider_ids(profile)
        pid = ids[0] if ids else None
        provider = admin.get("llm_providers", pid) if pid else None
        if not provider or not provider.get("enabled"):
            return None, None
        return {**profile, "ir_provider_id": pid}, {"id": pid, "name": provider["name"], "model": provider["model"], "api_model_id": variant_id(profile["id"], pid)}
    for profile, option in variants(admin):
        if option and option["api_model_id"] == requested_id:
            full = admin.get_with_secrets("video_models", profile["id"])
            return {**full, "ir_provider_id": option["id"]}, option
    return None, None


def ir_snapshot(profile):
    return copy.deepcopy({k: profile.get(k) for k in ("id", "name", "comfyui_instance_id", "comfyui_url", "comfyui_token", "config_json", "context_ir_enabled", "ir_provider_id", "system_prompt_id", "workflows_json")})

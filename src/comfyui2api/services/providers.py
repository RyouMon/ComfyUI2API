from __future__ import annotations

from typing import Any

from comfyui2api.clients.llm import OpenAICompatibleClient
from comfyui2api.persistence.llm_providers import provider_settings


def _connection_test_provider(payload: dict[str, Any], saved: dict[str, Any]) -> dict[str, Any]:
    config = provider_settings(payload, saved)
    provider = {**saved, **payload, "config_json": config, "models": config["models"]}
    provider["model"] = str(payload.get("model") or "").strip() or config["models"][0]["model"]
    if saved and not str(payload.get("api_key") or "").strip():
        provider["api_key"] = saved.get("api_key", "")
    return provider



async def check_provider(settings, payload, saved):
    provider = _connection_test_provider(payload, saved)
    await OpenAICompatibleClient(settings).complete(
        provider, [{"role": "user", "content": "请仅回复 OK。"}], max_tokens=8,
    )
    return provider

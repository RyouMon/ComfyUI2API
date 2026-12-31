"""Backend health checks and compatibility exports for instance settings."""
from __future__ import annotations

import asyncio
import time

from comfyui2api.clients.tela import TelaClient
from comfyui2api.core.clock import utc_now
from comfyui2api.core.connection_urls import canonical_proxy_url, canonical_url
from comfyui2api.core.exceptions import TelaError
from comfyui2api.persistence.instances import (
    bind_instances,
    ensure_legacy_instance,
    hydrate_profile,
    migrate_instances,
    references,
)

__all__ = [
    "bind_instances",
    "canonical_proxy_url",
    "canonical_url",
    "check_health",
    "ensure_legacy_instance",
    "hydrate_profile",
    "migrate_instances",
    "ready_backend",
    "references",
]


def _required_weights(profile, plan):
    modes = (profile.get("config_json", {}).get("generation") or {}).get("modes")
    if not modes:
        return {plan["upstream_model"], *plan["mode_models"].values()}
    return {plan["mode_models"].get(mode, plan["upstream_model"]) for mode in modes}


def _routes_by_instance(admin):
    from comfyui2api.workflows.variants import variants

    routes = {}
    for profile, _ in variants(admin):
        for plan in profile.get("plans", []):
            routes.setdefault(plan["backend_id"], []).append(_required_weights(profile, plan))
        if not profile.get("plans"):
            for item in profile["workflows"]:
                routes[item.get("comfyui_instance_id") or profile.get("comfyui_instance_id")] = []
    return routes


async def ready_backend(manager, results=None):
    routes_by_id = _routes_by_instance(manager.admin)
    # Prefer an explicit Tela route over a potentially offline seeded ComfyUI instance.
    for key, routes in sorted(routes_by_id.items(), key=lambda item: not item[1]):
        instance = manager.admin.get_with_secrets("comfyui_instances", key)
        if not instance or not instance["enabled"]:
            continue
        result = (results or {}).get(key) or await check_health(manager.settings, manager.comfy._transport, instance)
        available = {card["id"] for card in result.get("models", [])}
        if result["ok"] and (not routes or any(models <= available for models in routes)):
            return instance["kind"]
    return None


async def _tela_health(instance, transport):
    start = time.monotonic()
    result = {"instance_id": instance["id"], "checked_at": utc_now(), "kind": "tela", "ok": False}
    try:
        async with TelaClient(instance, transport, timeout=8) as client:
            result.update(await asyncio.wait_for(client.health(), timeout=15))
    except TelaError as exc:
        result.update(code=exc.code, message=str(exc))
    except (ValueError, AttributeError, TypeError, asyncio.TimeoutError):
        result.update(code="TELA_PROTOCOL", message="Tela 探测超时或响应无效")
    result["latency_ms"] = round((time.monotonic() - start) * 1000)
    return result


async def check_health(settings, transport, instance):
    from dataclasses import replace

    if instance.get("kind") == "tela":
        return await _tela_health(instance, transport)

    from comfyui2api.clients.comfyui import ComfyUIClient, ComfyUIError
    start = time.monotonic()
    result = {"instance_id": instance["id"], "checked_at": utc_now(), "ok": False}
    client = ComfyUIClient(
        replace(settings, comfyui_timeout_seconds=8),
        transport=transport,
        base_url=instance["base_url"],
        bearer_token=instance["comfyui_token"],
        auth_mode=instance.get("auth_mode", "bearer"),
        auth_username=instance.get("auth_username", "comfyui"),
        proxy_url=instance.get("proxy_url", ""),
        tls_verify=bool(instance.get("tls_verify", True)),
    )
    try:
        await client.start()
        stats, queue = await asyncio.wait_for(asyncio.gather(client.system_stats(), client.queue_status()), timeout=10)
        if not isinstance(stats.get("system"), dict) or not isinstance(stats.get("devices"), list):
            raise ComfyUIError("服务返回的不是有效的 ComfyUI 状态", "COMFYUI_PROTOCOL")
        result.update(ok=True, message="连接正常", version=stats["system"].get("comfyui_version"),
                      queue={"running": len(queue["queue_running"]), "pending": len(queue["queue_pending"])},
                      devices=[{k: device.get(k) for k in ("name", "type", "vram_total", "vram_free")} for device in stats["devices"] if isinstance(device, dict)])
    except (ComfyUIError, asyncio.TimeoutError) as exc:
        code = exc.code if isinstance(exc, ComfyUIError) else "COMFYUI_TIMEOUT"
        messages = {"COMFYUI_AUTH": "鉴权失败，请检查 Token", "COMFYUI_TIMEOUT": "连接超时，请检查地址与网络", "COMFYUI_UNAVAILABLE": "无法连接，请检查 ComfyUI 是否已启动", "COMFYUI_PROTOCOL": "地址可访问，但返回的不是有效的 ComfyUI 状态"}
        result.update(code=code, message=messages.get(code, "ComfyUI 返回异常响应，请检查服务地址"))
    finally:
        await client.close()
    result["latency_ms"] = round((time.monotonic() - start) * 1000)
    return result

"""ComfyUI health checks and compatibility exports for instance settings."""
from __future__ import annotations

from comfyui2api.core.clock import utc_now
from comfyui2api.core.connection_urls import canonical_proxy_url, canonical_url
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
    "references",
]


async def check_health(settings, transport, instance):
    import asyncio
    import time
    from dataclasses import replace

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

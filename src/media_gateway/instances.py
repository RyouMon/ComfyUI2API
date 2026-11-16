"""ComfyUI connection registry and immutable per-task connection snapshots."""
from __future__ import annotations

import copy
import json
import uuid
from urllib.parse import urlsplit, urlunsplit


def canonical_url(value: str) -> str:
    value = value.strip() if isinstance(value, str) else value
    if not isinstance(value, str) or any(c.isspace() for c in value):
        raise ValueError("ComfyUI 地址必须是完整的 HTTP 或 HTTPS 地址")
    try:
        parts = urlsplit(value.strip())
        _ = parts.port
    except ValueError as exc:
        raise ValueError("ComfyUI 地址或端口无效") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("ComfyUI 地址必须是完整的 HTTP 或 HTTPS 地址")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("地址不能包含账号、密码、查询参数或片段；请单独填写 Token")
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def canonical_proxy_url(value: str) -> str:
    """Validate an optional HTTP(S) proxy without accepting embedded credentials."""
    value = str(value or "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError as exc:
        raise ValueError("代理地址或端口无效") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("代理地址必须是 HTTP 或 HTTPS 地址")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in {"", "/"}:
        raise ValueError("代理地址不能包含账号、密码、路径、查询参数或片段")
    return urlunsplit((parts.scheme, parts.netloc.lower(), "", "", ""))


def ensure_legacy_instance(admin, url, token):
    """Deduplicate old inline connections without exposing credential hashes."""
    from .admin_store import utc_now
    url = canonical_url(url)
    token = str(token or "")
    row = admin.connection.execute(
        "SELECT id FROM comfyui_instances WHERE base_url=? AND comfyui_token=?", (url, token)
    ).fetchone()
    if row:
        return row["id"]
    iid = "comfyui-" + uuid.uuid4().hex[:12]
    host = urlsplit(url).hostname
    name = "本机 ComfyUI" if host in {"host.docker.internal", "localhost", "127.0.0.1", "::1"} else "ComfyUI · " + str(host)
    now = utc_now()
    admin.connection.execute(
        "INSERT INTO comfyui_instances (id,name,base_url,comfyui_token,enabled,description,created_at,updated_at) VALUES (?,?,?,?,1,?,?,?)",
        (iid, name, url, token, "从现有模型连接自动迁移", now, now),
    )
    return iid


def bind_instances(admin, workflows, instance_id=None):
    """Persist references only. Legacy connection payloads remain importable."""
    bound = []
    for workflow in workflows:
        item = dict(workflow)
        # A reference wins over a resolved/legacy URL included by old clients.
        iid = item.get("comfyui_instance_id")
        if not iid and item.get("comfyui_url"):
            iid = ensure_legacy_instance(admin, item["comfyui_url"], item.get("comfyui_token", ""))
        iid = iid or instance_id
        if not iid:
            raise ValueError("请选择 ComfyUI 实例")
        if not admin.get("comfyui_instances", iid):
            raise ValueError("ComfyUI 实例不存在：" + str(iid))
        for key in ("comfyui_url", "comfyui_token", "comfyui_token_configured", "comfyui_instance_name", "comfyui_instance_enabled", "url", "token"):
            item.pop(key, None)
        item["comfyui_instance_id"] = iid
        bound.append(item)
    if not instance_id:
        instance_id = next(item for item in bound if item.get("enabled", True))["comfyui_instance_id"]
    if not admin.get("comfyui_instances", instance_id):
        raise ValueError("ComfyUI 实例不存在：" + str(instance_id))
    for item in bound:
        if item["comfyui_instance_id"] == instance_id:
            item["comfyui_instance_id"] = None  # Follow the model default, including future edits.
    return instance_id, bound


def migrate_instances(admin):
    with admin._lock, admin.connection:
        for row in admin.connection.execute("SELECT * FROM video_models WHERE comfyui_instance_id IS NULL OR comfyui_instance_id='' ").fetchall():
            profile = dict(row)
            workflows = json.loads(profile["workflows_json"])
            for item in workflows:
                item["comfyui_url"] = item.get("comfyui_url") or profile["comfyui_url"]
                if "comfyui_token" not in item:
                    item["comfyui_token"] = profile["comfyui_token"]
            iid, workflows = bind_instances(admin, workflows)
            admin.connection.execute(
                "UPDATE video_models SET comfyui_instance_id=?,workflows_json=?,comfyui_url='',comfyui_token='' WHERE id=?",
                (iid, json.dumps(workflows, ensure_ascii=False), profile["id"]),
            )


def references(admin, iid):
    return [{"id": row["id"], "name": row["name"]} for row in admin.connection.execute(
        "SELECT id,name FROM video_models WHERE comfyui_instance_id=? OR EXISTS (SELECT 1 FROM json_each(video_models.workflows_json) WHERE json_extract(value,'$.comfyui_instance_id')=?) ORDER BY name",
        (iid, iid),
    ).fetchall()]


def hydrate_profile(admin, profile):
    """Resolve now and keep the result in the accepted task, never at execution time."""
    if not profile.get("comfyui_instance_id"):
        return profile
    result = copy.deepcopy(profile)
    default = admin.get_with_secrets("comfyui_instances", profile["comfyui_instance_id"])
    if not default:
        raise ValueError("模型引用的 ComfyUI 实例已不存在")
    result.update(
        comfyui_url=default["base_url"],
        comfyui_token=default["comfyui_token"],
        comfyui_auth_mode=default.get("auth_mode", "bearer"),
        comfyui_auth_username=default.get("auth_username", "comfyui"),
        comfyui_proxy_url=default.get("proxy_url", ""),
        comfyui_tls_verify=bool(default.get("tls_verify", True)),
    )
    for workflow in result["workflows_json"]:
        iid = workflow.get("comfyui_instance_id") or profile["comfyui_instance_id"]
        instance = admin.get_with_secrets("comfyui_instances", iid)
        if not instance:
            raise ValueError("工作流引用的 ComfyUI 实例已不存在")
        workflow.update(comfyui_instance_id=iid, comfyui_instance_name=instance["name"],
                        comfyui_instance_enabled=bool(instance["enabled"]),
                        comfyui_url=instance["base_url"], comfyui_token=instance["comfyui_token"],
                        comfyui_auth_mode=instance.get("auth_mode", "bearer"),
                        comfyui_auth_username=instance.get("auth_username", "comfyui"),
                        comfyui_proxy_url=instance.get("proxy_url", ""),
                        comfyui_tls_verify=bool(instance.get("tls_verify", True)))
    return result


async def check_health(settings, transport, instance):
    import asyncio
    import time
    from dataclasses import replace
    from .admin_store import utc_now
    from .comfy import ComfyUIClient, ComfyUIError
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

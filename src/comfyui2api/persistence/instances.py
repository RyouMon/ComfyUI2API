"""ComfyUI instance settings, workflow references and legacy connection migration."""
from __future__ import annotations

import copy
import json
import uuid
from typing import Any
from urllib.parse import urlsplit

from comfyui2api.core.clock import utc_now
from comfyui2api.core.connection_urls import canonical_proxy_url, canonical_url


def _authentication(values: dict[str, Any]) -> tuple[str, str]:
    mode = str(values.get("auth_mode") or "bearer").strip().lower()
    if mode not in {"bearer", "basic", "none"}:
        raise ValueError("认证方式必须是 Bearer、HTTP Basic 或无认证")
    username = str(values.get("auth_username") or "comfyui").strip()
    if "\n" in username or "\r" in username:
        raise ValueError("Basic 用户名不能包含换行")
    if mode == "basic" and not username:
        raise ValueError("HTTP Basic 认证必须填写用户名")
    return mode, username or "comfyui"


def _backend_kind(values, existing_raw, base_url, mode):
    kind = values.get("kind", "comfyui")
    if kind not in ("comfyui", "tela") or existing_raw.get("kind", kind) != kind:
        raise ValueError("请选择有效的后端类型，已有实例不能更改类型")
    if kind == "tela" and base_url.endswith("/v1"):
        raise ValueError("请填写 Tela 服务根地址，省略 /v1")
    if kind == "tela" and mode == "basic":
        raise ValueError("Tela 仅支持 Bearer 或无认证")
    return kind


def instance_fields(payload: dict[str, Any], existing_raw: dict[str, Any]) -> dict[str, Any]:
    """Return writable columns for an insert or a partial update."""
    values = {**existing_raw, **payload}
    name = str(values.get("name", "")).strip()
    if not name:
        raise ValueError("请填写实例名称")
    base_url = canonical_url(values.get("base_url", ""))
    token = "" if payload.get("clear_token") else str(
        payload.get("token") or payload.get("comfyui_token") or existing_raw.get("comfyui_token", "")
    )
    if "\n" in token or "\r" in token:
        raise ValueError("Token 不能包含换行")
    enabled = int(bool(values.get("enabled", True)))
    mode, username = _authentication(values)
    # A supplied setting is a JSON boolean. Old SQLite rows contain integer 0/1.
    if "tls_verify" in payload and not isinstance(payload["tls_verify"], bool):
        raise ValueError("ComfyUI TLS 校验开关必须是 true 或 false")
    kind = _backend_kind(values, existing_raw, base_url, mode)
    fields = {
        "kind": kind,
        "resource_group": str(values.get("resource_group") or "").strip(),
        "name": name,
        "base_url": base_url,
        "comfyui_token": token,
        "enabled": enabled,
        "auth_mode": mode,
        "auth_username": username,
        "proxy_url": canonical_proxy_url(values.get("proxy_url", "")),
        "tls_verify": int(bool(values.get("tls_verify", True))),
    }
    if "description" in payload:
        fields["description"] = payload["description"]
    return fields


def ensure_legacy_instance(admin, url, token):
    """Deduplicate old inline connections within the caller's transaction."""
    url = canonical_url(url)
    token = str(token or "")
    row = admin.connection.execute(
        "SELECT id FROM comfyui_instances WHERE kind='comfyui' AND base_url=? AND comfyui_token=?", (url, token)
    ).fetchone()
    if row:
        return row["id"]
    iid = "comfyui-" + uuid.uuid4().hex[:12]
    host = urlsplit(url).hostname
    local = host in {"host.docker.internal", "localhost", "127.0.0.1", "::1"}
    name = "本机 ComfyUI" if local else "ComfyUI · " + str(host)
    now = utc_now()
    admin.connection.execute(
        """INSERT INTO comfyui_instances
           (id,name,base_url,comfyui_token,enabled,description,created_at,updated_at)
           VALUES (?,?,?,?,1,?,?,?)""",
        (iid, name, url, token, "从现有模型连接自动迁移", now, now),
    )
    return iid


def _bind_workflow(admin, workflow, default_id):
    item = dict(workflow)
    # An explicit reference wins over any legacy URL sent by an older client.
    iid = item.get("comfyui_instance_id")
    if not iid and item.get("comfyui_url"):
        iid = ensure_legacy_instance(admin, item["comfyui_url"], item.get("comfyui_token", ""))
    iid = iid or default_id
    if not iid:
        raise ValueError("请选择 ComfyUI 实例")
    if (admin.get("comfyui_instances", iid) or {}).get("kind") != "comfyui":
        raise ValueError("ComfyUI 实例不存在：" + str(iid))
    for key in (
        "comfyui_url", "comfyui_token", "comfyui_token_configured",
        "comfyui_instance_name", "comfyui_instance_enabled", "url", "token",
    ):
        item.pop(key, None)
    item["comfyui_instance_id"] = iid
    return item


def bind_instances(admin, workflows, instance_id=None):
    """Persist a model default and only the workflow references that override it."""
    bound = [_bind_workflow(admin, workflow, instance_id) for workflow in workflows]
    if not instance_id:
        instance_id = next(item for item in bound if item.get("enabled", True))["comfyui_instance_id"]
    if (admin.get("comfyui_instances", instance_id) or {}).get("kind") != "comfyui":
        raise ValueError("ComfyUI 实例不存在：" + str(instance_id))
    for item in bound:
        if item["comfyui_instance_id"] == instance_id:
            item["comfyui_instance_id"] = None
    return instance_id, bound


def migrate_instances(admin):
    with admin._lock, admin.connection:
        rows = admin.connection.execute(
            "SELECT * FROM video_models WHERE execution_json IS NULL AND (comfyui_instance_id IS NULL OR comfyui_instance_id='')"
        ).fetchall()
        for row in rows:
            workflows = json.loads(row["workflows_json"])
            for item in workflows:
                item["comfyui_url"] = item.get("comfyui_url") or row["comfyui_url"]
                if "comfyui_token" not in item:
                    item["comfyui_token"] = row["comfyui_token"]
            iid, workflows = bind_instances(admin, workflows)
            admin.connection.execute(
                """UPDATE video_models
                   SET comfyui_instance_id=?, workflows_json=?, comfyui_url='', comfyui_token=''
                   WHERE id=?""",
                (iid, json.dumps(workflows, ensure_ascii=False), row["id"]),
            )


def references(admin, iid):
    rows = admin.connection.execute(
        """SELECT id,name FROM video_models
           WHERE json_extract(execution_json,'$.backend_id')=? OR comfyui_instance_id=? OR EXISTS (
               SELECT 1 FROM json_each(video_models.workflows_json)
               WHERE json_extract(value,'$.comfyui_instance_id')=?
           )
           ORDER BY name""",
        (iid, iid, iid),
    ).fetchall()
    return [{"id": row["id"], "name": row["name"]} for row in rows]


def _connection_settings(instance):
    return {
        "resource_group": instance.get("resource_group", ""),
        "comfyui_url": instance["base_url"],
        "comfyui_token": instance["comfyui_token"],
        "comfyui_auth_mode": instance.get("auth_mode", "bearer"),
        "comfyui_auth_username": instance.get("auth_username", "comfyui"),
        "comfyui_proxy_url": instance.get("proxy_url", ""),
        "comfyui_tls_verify": bool(instance.get("tls_verify", True)),
    }


def hydrate_profile(admin, profile):
    """Snapshot connection settings when accepting the task."""
    if not profile.get("comfyui_instance_id"):
        return profile
    result = copy.deepcopy(profile)
    default = admin.get_with_secrets("comfyui_instances", profile["comfyui_instance_id"])
    if not default:
        raise ValueError("模型引用的 ComfyUI 实例已不存在")
    result.update(_connection_settings(default))
    for workflow in result["workflows_json"]:
        iid = workflow.get("comfyui_instance_id") or profile["comfyui_instance_id"]
        instance = admin.get_with_secrets("comfyui_instances", iid)
        if not instance:
            raise ValueError("工作流引用的 ComfyUI 实例已不存在")
        workflow.update(
            comfyui_instance_id=iid,
            comfyui_instance_name=instance["name"],
            comfyui_instance_enabled=bool(instance["enabled"]),
            **_connection_settings(instance),
        )
    return result

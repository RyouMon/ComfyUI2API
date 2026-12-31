from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from comfyui2api.core.clock import utc_now
from comfyui2api.core.exceptions import ConfigurationConflict
from comfyui2api.core.providers import provider_ids
from comfyui2api.core.tela import endpoint_id
from comfyui2api.persistence import instances
from comfyui2api.persistence.chat import ChatRepository
from comfyui2api.persistence.configurations import CONFIG_TABLES, write_configuration
from comfyui2api.persistence.content import guide_fields
from comfyui2api.persistence.defaults import DefaultRecords
from comfyui2api.persistence.json_fields import decode_json as _decode_json
from comfyui2api.persistence.json_fields import encode_json as _json
from comfyui2api.persistence.llm_providers import (
    provider_fields,
    provider_key,
    provider_models,
)
from comfyui2api.persistence.media_cache import MediaCache
from comfyui2api.persistence.provider_references import sync_provider_references
from comfyui2api.persistence.request_logs import RequestLogs
from comfyui2api.persistence.video_models import video_model_fields
from comfyui2api.persistence.workflows import (
    legacy_workflow,
    materialise_workflow,
    public_workflows,
)


def _check_revision(table, payload, existing):
    if table == "video_models" and "if_updated_at" in payload:
        if not existing or existing["updated_at"] != payload["if_updated_at"]:
            raise ConfigurationConflict("模型已被其他编辑者更新，请刷新后再保存")


class AdminRepository(DefaultRecords, RequestLogs, ChatRepository, MediaCache):
    """Configuration, request history, chat and cache share one SQLite writer."""
    def migrate_instances(self) -> None:
        instances.migrate_instances(self)

    def list_comfyui_instances(self) -> list[dict[str, Any]]:
        return [item for item in self.list_backends() if item["kind"] == "comfyui"]

    def list_backends(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{**item, "models": instances.references(self, item["id"])} for item in self._list("comfyui_instances")]

    def _list(self, table: str, order: str = "updated_at DESC") -> list[dict[str, Any]]:
        with self._lock:
            rows = self.connection.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
        return [self._row(row) for row in rows]

    def list_llm_providers(self) -> list[dict[str, Any]]:
        return self._list("llm_providers")

    def enabled_instance_ids(self) -> set[str]:
        with self._lock:
            return {r[0] for r in self.connection.execute("SELECT id FROM comfyui_instances WHERE enabled = 1")}

    def list_video_models(self) -> list[dict[str, Any]]:
        return self._list("video_models")

    def list_skills(self) -> list[dict[str, Any]]:
        skills = self._list("prompt_skills")
        for item in skills:
            if item["id"] == self.policy.skill_id:
                item["source"] = self.policy.official_source(item["content"])
        return skills

    def list_system_prompts(self) -> list[dict[str, Any]]:
        return self._list("system_prompts")

    def get(self, table: str, item_id: str) -> dict[str, Any] | None:
        if table not in CONFIG_TABLES:
            raise ValueError("不允许读取此配置表")
        with self._lock:
            row = self.connection.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        return self._row(row) if row else None

    def get_with_secrets(self, table: str, item_id: str) -> dict[str, Any] | None:
        if table not in {"llm_providers", "video_models", "comfyui_instances"}:
            raise ValueError("仅供应商和视频模型支持内部密钥读取")
        with self._lock:
            row = self.connection.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["config_json"] = _decode_json(result.get("config_json"), {})
        if table == "llm_providers":
            result["models"] = provider_models((result["config_json"] or {}).get("models"), result.get("model"))
        if table == "video_models":
            result["ir_provider_ids"] = provider_ids(result)
            result.pop("ir_provider_ids_json", None)
            if result.get("execution_json"):
                return self._tela_profile(result)
            result.pop("execution_json", None)
            result["workflows_json"] = [materialise_workflow(item) for item in (_decode_json(result.get("workflows_json"), legacy_workflow(result)) or []) if isinstance(item, dict)]
            result = instances.hydrate_profile(self, result)
        return result

    def _tela_profile(self, profile):
        plan = _decode_json(profile.pop("execution_json"), {})
        backend = self.get("comfyui_instances", plan["backend_id"])
        profile.update(plans=[plan], workflows_json=[], workflows=[])
        if not backend or backend["kind"] != "tela" or not backend["enabled"]:
            profile["enabled"] = False
            return profile
        profile.update(backend_signature=endpoint_id(backend), backend_name=backend["name"])
        return profile

    def get_raw(self, table: str, item_id: str) -> dict[str, Any] | None:
        if table not in CONFIG_TABLES:
            raise ValueError("不允许读取此配置表")
        with self._lock:
            row = self.connection.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None

    def list_guides(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._row(r) for r in self.connection.execute("SELECT * FROM model_guides ORDER BY name").fetchall()]


    def set_guide(self, profile_id: str, config: dict) -> None:
        with self._lock, self.connection:
            self.connection.execute("UPDATE video_models SET config_json=? WHERE id=?", (_json(config), profile_id))

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {
                "comfyui_instances": int(self.connection.execute("SELECT COUNT(*) FROM comfyui_instances").fetchone()[0]),
                "llm_providers": int(self.connection.execute("SELECT COUNT(*) FROM llm_providers").fetchone()[0]),
                "video_models": int(self.connection.execute("SELECT COUNT(*) FROM video_models").fetchone()[0]),
                "skills": int(self.connection.execute("SELECT COUNT(*) FROM prompt_skills").fetchone()[0]),
                "system_prompts": int(self.connection.execute("SELECT COUNT(*) FROM system_prompts").fetchone()[0]),
                "requests": int(self.connection.execute("SELECT COUNT(*) FROM request_logs WHERE deleted = 0").fetchone()[0]),
            }

    def upsert(self, table: str, payload: dict[str, Any], item_id: str | None = None) -> dict[str, Any]:
        if table not in CONFIG_TABLES:
            raise ValueError("不支持的配置类型")
        now = utc_now()
        payload_id = str(payload.get("id") or "").strip()
        key = str(item_id).strip() if item_id else payload_id or f"{table.rstrip('s')}-{uuid.uuid4().hex[:12]}"
        with self._lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            existing = self.get_raw(table, key)
            _check_revision(table, payload, existing)
            result_key = key
            if table == "llm_providers":
                result_key = provider_key(self.connection, key, payload_id if existing and item_id else "")

            # Binding legacy workflows can itself insert instances. Keep it in this transaction.
            fields = self._configuration_fields(table, key, payload, existing or {})
            write_configuration(
                self.connection, table, key, fields,
                exists=existing is not None, result_key=result_key, now=now,
            )
            if result_key != key:
                sync_provider_references(self.connection, key, result_key, now)
        return self.get(table, result_key) or {}

    def _configuration_fields(
        self, table: str, key: str, payload: dict[str, Any], existing: dict[str, Any],
    ) -> dict[str, Any]:
        if table == "comfyui_instances":
            return instances.instance_fields(payload, existing)
        if table == "llm_providers":
            return provider_fields(payload, existing)
        if table == "video_models":
            return video_model_fields(self, key, payload, existing, self.policy.validate_model)
        if table == "model_guides":
            return guide_fields(payload, existing, self.policy.normalize_skills)
        return payload

    def delete(self, table: str, item_id: str) -> bool:
        if table not in CONFIG_TABLES:
            raise ValueError("不支持的配置类型")
        with self._lock, self.connection:
            if table == "comfyui_instances":
                used = instances.references(self, item_id)
                if used:
                    raise ValueError("实例仍被生成模型引用，请先切换实例：" + "、".join(m["name"] for m in used))
            if table == "model_guides" and self.connection.execute("SELECT 1 FROM video_models WHERE json_extract(config_json, '$.guide_id')=?", (item_id,)).fetchone():
                raise ValueError("此指南仍被生成模型引用，请先更换模型指南")
            cursor = self.connection.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))
            if table == "llm_providers" and cursor.rowcount == 1:
                sync_provider_references(self.connection, item_id, None, utc_now())
        return cursor.rowcount == 1

    def _row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        result["config_json"] = _decode_json(result.get("config_json"), {})
        if "model" in result:
            result["models"] = provider_models((result["config_json"] or {}).get("models"), result.get("model"))
        if "skills_json" in result:
            result["skills_json"] = [self.policy.materialize_skill(s) for s in _decode_json(result["skills_json"], [])]
        if "workflows_json" in result:
            result["ir_provider_ids"] = provider_ids(result)
            result.pop("ir_provider_ids_json", None)
            execution = result.pop("execution_json", None)
            if execution:
                result["plans"] = [_decode_json(execution, {})]
            workflows = _decode_json(result.get("workflows_json"), legacy_workflow(result))
            result["workflows_json"] = public_workflows(workflows)
            result["workflows"] = result["workflows_json"]
            try:
                result["capabilities"] = self.policy.model_capabilities(result)
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                result["configuration_error"] = str(exc)
                result["capabilities"] = {}
        return _redact(result)


def _redact(result):
    for key in ("enabled", "context_ir_enabled", "tls_verify"):
        if key in result:
            result[key] = bool(result[key])
    if "api_key" in result:
        result["api_key_configured"] = bool(result.pop("api_key"))
    if "comfyui_token" in result:
        result["comfyui_token_configured"] = bool(result.pop("comfyui_token"))
    if result.get("kind") == "tela" and "comfyui_token_configured" in result:
        result["token_configured"] = result["comfyui_token_configured"]
    if "workflows_json" in result and (result.get("comfyui_instance_id") or result.get("plans")):
        result.pop("comfyui_url", None)
        result.pop("comfyui_token_configured", None)
    return result

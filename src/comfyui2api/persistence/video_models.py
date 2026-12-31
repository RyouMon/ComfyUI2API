"""Resolve a generation model patch, validate its dependencies and persist only instance IDs."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any, Protocol

from comfyui2api.core.providers import provider_ids
from comfyui2api.core.tela import validate_plan
from comfyui2api.persistence.bindings import normalise_bindings
from comfyui2api.persistence.instances import bind_instances
from comfyui2api.persistence.json_fields import config_object, encode_json
from comfyui2api.persistence.workflows import workflows_for_write


class ModelStore(Protocol):
    @property
    def connection(self) -> sqlite3.Connection: ...

    def get(self, table: str, item_id: str) -> dict[str, Any] | None: ...


def _provider_selection(payload: dict[str, Any], existing: dict[str, Any]) -> list[str]:
    if payload.get("ir_use_all"):
        return []
    ids = payload.get("ir_provider_ids")
    if ids is None:
        if "ir_provider_id" in payload:
            ids = [payload["ir_provider_id"]] if payload["ir_provider_id"] else []
        else:
            ids = provider_ids(existing)
    elif ids == [] and "context_ir_enabled" not in payload:
        raise ValueError("请至少选择一个 LLM，或使用全部已配置 LLM")
    if not isinstance(ids, list) or any(not isinstance(pid, str) or not pid.strip() for pid in ids):
        raise ValueError("用于 IR 的 LLM 必须是供应商 ID 数组")
    return list(dict.fromkeys(ids))


def _validate_ir(
    store: ModelStore, guide_id: Any, ids: list[str], enabled: bool, *, retained: bool
) -> None:
    guide = store.get("model_guides", str(guide_id)) if guide_id else None
    if guide_id and not guide:
        raise ValueError("模型指南不存在")
    if not enabled:
        return
    if not guide or not guide.get("enabled"):
        raise ValueError("启用 Context IR 必须选择已启用的模型指南")
    if not ids:
        return
    providers = [store.get("llm_providers", pid) for pid in ids]
    active = sum(bool(p and p.get("enabled")) for p in providers)
    # An edit outside IR must preserve the saved order, including temporarily
    # disabled providers. Routing already filters those providers at read time.
    if retained and all(providers) and active:
        return
    if active != len(ids):
        raise ValueError("用于 Context IR 的 LLM 必须全部存在且已启用")


def _parameter_keys(schema: Any) -> set[str]:
    from jsonschema import Draft202012Validator, SchemaError

    if not isinstance(schema, dict) or schema.get("type") != "object" or schema.get("additionalProperties") is not False:
        raise ValueError("扩展参数 Schema 必须是 object 且 additionalProperties=false")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        # The full exception includes the submitted schema and validator internals.
        raise ValueError("扩展参数 Schema 不符合 JSON Schema 2020-12 规范") from exc
    return set(schema.get("properties", {}))


def _bound_parameters(workflow: dict[str, Any]) -> set[str]:
    bindings = workflow["input_bindings"]
    if not workflow["api_json"]:
        # A file-only workflow still needs unique keys and complete target coordinates.
        bindings = normalise_bindings(bindings, None, workflow["id"])
    return {
        binding["key"].removeprefix("parameters.")
        for binding in bindings if binding["key"].startswith("parameters.")
    }


def _validate_parameters(schema: Any, workflows: list[dict[str, Any]]) -> None:
    keys = _parameter_keys(schema)
    for workflow in workflows:
        bound = _bound_parameters(workflow)
        # Drafts may be incomplete, but must not introduce undeclared parameters.
        if bound - keys or (workflow["enabled"] and keys - bound):
            raise ValueError(f"工作流 {workflow['id']} 的扩展参数必须逐一绑定工作流输入")


def _use_tela(payload, existing):
    if "execution_json" in payload:
        raise ValueError("请使用 plans 配置执行方案")
    if "plans" in payload and existing and not existing.get("execution_json"):
        raise ValueError("请新建模型以切换生成后端类型")
    return "plans" in payload or bool(existing.get("execution_json"))


def video_model_fields(
    store: ModelStore,
    key: str,
    payload: dict[str, Any],
    existing: dict[str, Any],
    validate_config: Callable[[str, dict[str, Any]], None],
) -> dict[str, Any]:
    ids = _provider_selection(payload, existing)
    config = config_object(payload.get("config_json", existing.get("config_json", {})), "生成模型高级配置")
    validate_config(key, config)
    enabled = bool(payload.get("context_ir_enabled", existing.get("context_ir_enabled", "plans" not in payload)))
    retained = bool(existing.get("context_ir_enabled")) and not {
        "ir_provider_id", "ir_provider_ids", "ir_use_all", "context_ir_enabled"
    }.intersection(payload)
    _validate_ir(store, config.get("guide_id"), ids, enabled, retained=retained)
    if _use_tela(payload, existing):
        return _tela_fields(store, payload, existing, config, ids, enabled)
    workflows = workflows_for_write(payload, existing)
    if "parameters_schema" in config:
        _validate_parameters(config["parameters_schema"], workflows)
    if not enabled and len(workflows) > 1:
        raise ValueError("关闭 Context IR 的生成模型只能配置一个 ComfyUI JSON 工作流")

    default_id = payload.get("comfyui_instance_id", existing.get("comfyui_instance_id"))
    instance_id, workflows = bind_instances(store, workflows, default_id)
    selected = next(item for item in workflows if item["enabled"])
    fields = {
        **payload,
        "ir_provider_ids_json": encode_json(ids),
        "ir_provider_id": ids[0] if ids else None,
        "context_ir_enabled": int(enabled),
        "comfyui_instance_id": instance_id,
        "workflows_json": encode_json(workflows),
        "workflow_path": selected["path"],
        "output_node_id": selected["output_node_id"],
        "comfyui_url": "",
        "comfyui_token": "",
    }
    if "config_json" in fields and not isinstance(fields["config_json"], str):
        fields["config_json"] = encode_json(fields["config_json"])
    return fields


def _tela_fields(store, payload, existing, config, ids, enabled):
    if "parameters_schema" in config and _parameter_keys(config["parameters_schema"]):
        raise ValueError("Tela 参数请在采样方案中配置")
    if "plans" in payload:
        plans = payload["plans"]
        if not isinstance(plans, list) or len(plans) != 1:
            raise ValueError("请为 Tela 模型设置一个执行方案")
        value = plans[0]
    else:
        value = config_object(existing["execution_json"], "执行方案")
    plan = validate_plan(value, config)
    backend = store.get("comfyui_instances", plan["backend_id"])
    if not backend or backend.get("kind") != "tela":
        raise ValueError("请选择有效的 Tela 后端")
    if payload.get("workflows") or payload.get("workflows_json") or payload.get("comfyui_instance_id"):
        raise ValueError("Tela 执行方案不能同时配置 ComfyUI 工作流")
    return {
        **{k: payload[k] for k in ("name", "description", "enabled") if k in payload},
        "config_json": encode_json(config),
        "execution_json": encode_json(plan),
        "ir_provider_ids_json": encode_json(ids),
        "ir_provider_id": ids[0] if ids else None,
        "context_ir_enabled": int(enabled),
        "comfyui_instance_id": None, "comfyui_url": "", "comfyui_token": "",
        "workflows_json": "[]", "workflow_path": "", "output_node_id": "",
    }

"""Provider identity, connection options and the ordered model directory."""
from __future__ import annotations

import sqlite3
from typing import Any

from comfyui2api.core.connection_urls import canonical_proxy_url
from comfyui2api.persistence.json_fields import config_object, decode_json, encode_json


def _positive_integer(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if isinstance(value, float) and value != number:
        return None
    return number if number > 0 else None


def _directory_entry(item: Any, *, strict: bool) -> dict[str, Any] | None:
    if isinstance(item, str):
        return {"model": item.strip(), "name": item.strip()}
    if not isinstance(item, dict):
        return None

    model = str(item.get("model") or item.get("id") or "").strip()
    entry: dict[str, Any] = {"model": model, "name": str(item.get("name") or model).strip() or model}
    for key, label in (("max_tokens", "输出额度"), ("context_length", "上下文长度")):
        raw = item.get(key)
        limit = _positive_integer(raw)
        if limit is not None:
            entry[key] = limit
        elif strict and raw not in (None, ""):
            raise ValueError(f"模型 {model or '未命名'} 的{label}必须是正整数")
    return entry


def provider_models(value: Any, fallback: Any = "", *, strict: bool = False) -> list[dict[str, Any]]:
    """Validate every entry on write, tolerate old rows on read, keep the first duplicate."""
    items = decode_json(value, [])
    by_model: dict[str, dict[str, Any]] = {}
    if isinstance(items, list):
        for item in items:
            entry = _directory_entry(item, strict=strict)
            if entry and entry["model"]:
                by_model.setdefault(entry["model"], entry)
    if by_model:
        return list(by_model.values())
    model = str(fallback or "").strip()
    return [{"model": model, "name": model}] if model else []


def provider_key(connection: sqlite3.Connection, key: str, requested: str) -> str:
    target = requested or key
    if any(c in target for c in (":", "/", "\\", "\n", "\r", "\t", " ")):
        raise ValueError("LLM 提供商 ID 不能包含空格、冒号或斜杠")
    if target != key and connection.execute(
        "SELECT 1 FROM llm_providers WHERE id = ?", (target,)
    ).fetchone():
        raise ValueError(f"LLM 提供商 ID 已存在：{target}")
    return target


def _model_list(value: Any) -> list[Any]:
    items = decode_json(value, None)
    if not isinstance(items, list):
        raise ValueError("LLM 提供商模型列表必须是 JSON 数组")
    return items


def _provider_config(value: Any) -> dict[str, Any]:
    """Validate the same advanced settings for a save and a connection test."""
    config = config_object(value, "LLM 提供商高级配置")
    if "proxy_url" in config:
        config["proxy_url"] = canonical_proxy_url(config.get("proxy_url", ""))
    if "tls_verify" in config and not isinstance(config["tls_verify"], bool):
        raise ValueError("LLM TLS 校验开关必须是 true 或 false")
    if "models" in config:
        config["models"] = _model_list(config["models"])
    return config


def _models_for_write(
    payload: dict[str, Any], config: dict[str, Any], existing: dict[str, Any],
) -> Any:
    if "models" in payload:
        return _model_list(payload["models"])
    if "models" in config:
        return config.get("models")
    if "model" in payload and str(payload["model"]).strip() != existing.get("model"):
        return None
    # The directory is stored inside config_json, but is also a separate API field.
    previous = decode_json(existing.get("config_json"), {})
    return previous.get("models") if isinstance(previous, dict) else None


def provider_settings(payload: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    """Resolve an edit once for both persistence and a non-persistent connection test."""
    config = _provider_config(payload.get("config_json", existing.get("config_json", {})))
    models = provider_models(
        _models_for_write(payload, config, existing),
        payload.get("model", existing.get("model", "")),
        strict=True,
    )
    if not models:
        raise ValueError("LLM 提供商至少需要配置一个模型")
    config["models"] = models
    return config


def provider_fields(payload: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    config = provider_settings(payload, existing)
    return {**payload, "model": config["models"][0]["model"], "config_json": encode_json(config)}

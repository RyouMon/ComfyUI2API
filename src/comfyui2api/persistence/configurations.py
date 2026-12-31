"""SQLite writes common to the six admin configuration tables."""
from __future__ import annotations

import sqlite3
from typing import Any

# Only concrete columns may enter SQL. Request aliases, controls and IDs are handled separately.
_COLUMNS = {
    "comfyui_instances": {
        "kind", "resource_group", "name", "base_url", "comfyui_token", "description", "enabled",
        "auth_mode", "auth_username", "proxy_url", "tls_verify",
    },
    "llm_providers": {"name", "kind", "base_url", "chat_path", "api_key", "model", "enabled", "config_json"},
    "video_models": {
        "execution_json", "comfyui_instance_id", "name", "description", "workflow_path", "workflows_json",
        "comfyui_url", "comfyui_token", "output_node_id", "context_ir_enabled", "ir_provider_id",
        "ir_provider_ids_json", "system_prompt_id", "enabled", "config_json",
    },
    "model_guides": {"name", "description", "system_prompt", "skills_json", "enabled"},
    "prompt_skills": {"slug", "name", "description", "content", "enabled"},
    "system_prompts": {"name", "content", "enabled"},
}
CONFIG_TABLES = frozenset(_COLUMNS)


def write_configuration(
    connection: sqlite3.Connection,
    table: str,
    key: str,
    fields: dict[str, Any],
    *,
    exists: bool,
    result_key: str,
    now: str,
) -> None:
    """Use the caller's transaction. Preserve omitted columns and their SQLite defaults."""
    allowed = _COLUMNS[table]
    data = {name: value for name, value in fields.items() if name in allowed}
    if not data:
        raise ValueError("配置内容不能为空")
    if exists:
        if result_key != key:
            data["id"] = result_key
        data["updated_at"] = now
        assignment = ", ".join(f"{name} = ?" for name in data)
        connection.execute(f"UPDATE {table} SET {assignment} WHERE id = ?", [*data.values(), key])
    else:
        data["created_at"] = data["updated_at"] = now
        columns = ["id", *data]
        placeholders = ",".join("?" for _ in columns)
        connection.execute(
            f"INSERT INTO {table} ({','.join(columns)}) VALUES ({placeholders})", [key, *data.values()]
        )

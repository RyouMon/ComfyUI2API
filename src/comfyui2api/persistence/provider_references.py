"""Keep video model references consistent with a provider rename or removal."""
from __future__ import annotations

import sqlite3
from typing import Any

from comfyui2api.core.providers import provider_ids
from comfyui2api.persistence.json_fields import decode_json, encode_json


def _ir_references(
    row: dict[str, Any], old_id: str, new_id: str | None,
) -> tuple[str | None, list[str], bool]:
    ids = provider_ids(row)
    updated: list[str] = []
    for pid in ids:
        if pid != old_id:
            updated.append(pid)
        elif new_id:
            updated.append(new_id)
    updated = list(dict.fromkeys(updated))
    primary = row.get("ir_provider_id")
    if primary == old_id:
        return new_id or (updated[0] if updated else None), updated, True
    if updated and primary not in updated:
        return updated[0], updated, True
    return primary, updated, old_id in ids


def _media_config(raw: str, old_id: str, new_id: str | None) -> str | None:
    """Return None for untouched JSON so a change to IR alone preserves the original text."""
    config = decode_json(raw, {})
    media = config.get("media_understanding") if isinstance(config, dict) else None
    if not isinstance(media, dict):
        return None
    references = [k for k in ("vision_provider_id", "asr_provider_id") if media.get(k) == old_id]
    if not references:
        return None
    for key in references:
        if new_id:
            media[key] = new_id
        else:
            del media[key]
    return encode_json(config)


def sync_provider_references(
    connection: sqlite3.Connection, old_id: str, new_id: str | None, now: str,
) -> None:
    """Run in the same transaction as the provider row, including on delete."""
    rows = connection.execute(
        "SELECT id, ir_provider_id, ir_provider_ids_json, config_json FROM video_models"
    ).fetchall()
    if new_id is None:
        affected = [row["id"] for row in rows if provider_ids(dict(row)) == [old_id]]
        if affected:
            # Empty selections mean "all providers", including when IR is enabled later.
            raise ValueError("请先更换以下模型唯一指定的 LLM：" + "、".join(sorted(affected)))
    for row in rows:
        primary, ids, changed = _ir_references(dict(row), old_id, new_id)
        config = _media_config(row["config_json"], old_id, new_id)
        if not changed and config is None:
            continue
        connection.execute(
            """
            UPDATE video_models
            SET ir_provider_id = ?, ir_provider_ids_json = ?, config_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (primary, encode_json(ids), config or row["config_json"] or "{}", now, row["id"]),
        )

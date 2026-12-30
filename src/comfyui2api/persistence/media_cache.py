from __future__ import annotations

from typing import Any

from comfyui2api.core.clock import utc_now
from comfyui2api.persistence.database import AdminDatabase
from comfyui2api.persistence.json_fields import decode_json as _decode_json
from comfyui2api.persistence.json_fields import encode_json as _json


class MediaCache(AdminDatabase):
    def get_media_understanding_cache(self, cache_key: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._lock, self.connection:
            row = self.connection.execute(
                "SELECT * FROM media_understanding_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            payload = _decode_json(row["payload_json"], None)
            if not isinstance(payload, dict):
                return None
            self.connection.execute(
                "UPDATE media_understanding_cache SET last_used_at = ?, hit_count = hit_count + 1 WHERE cache_key = ?",
                (now, cache_key),
            )
            return {
                "cache_key": str(row["cache_key"]),
                "sha256": str(row["sha256"]),
                "kind": str(row["kind"]),
                "provider_id": str(row["provider_id"]),
                "model": str(row["model"]),
                "version": str(row["version"]),
                "payload": payload,
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
                "hit_count": int(row["hit_count"]) + 1,
            }

    def put_media_understanding_cache(
        self,
        cache_key: str,
        *,
        sha256: str,
        kind: str,
        provider_id: str,
        model: str,
        version: str,
        payload: dict[str, Any],
        max_entries: int = 2000,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self.connection:
            existing = self.connection.execute(
                "SELECT created_at FROM media_understanding_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            created_at = str(existing["created_at"]) if existing else now
            self.connection.execute(
                """
                INSERT OR REPLACE INTO media_understanding_cache (
                    cache_key, sha256, kind, provider_id, model, version,
                    payload_json, created_at, updated_at, last_used_at, hit_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    cache_key,
                    sha256,
                    kind,
                    provider_id,
                    model,
                    version,
                    _json(payload),
                    created_at,
                    now,
                    now,
                ),
            )
            self.connection.execute(
                """
                DELETE FROM media_understanding_cache
                WHERE rowid IN (
                    SELECT rowid FROM media_understanding_cache
                    ORDER BY last_used_at DESC, rowid DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (max(1, int(max_entries)),),
            )
        return {"cache_key": cache_key, "cached_at": now}

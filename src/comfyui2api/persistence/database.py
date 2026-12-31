from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from comfyui2api.persistence.json_fields import encode_json as _json
from comfyui2api.persistence.workflows import (
    normalise_workflows,
)


@dataclass(frozen=True)
class AdminPolicy:
    """Domain functions supplied by the application when opening its database."""

    skill_id: str
    default_system: str
    official_text: Callable
    official_source: Callable
    normalize_skills: Callable
    materialize_skill: Callable
    validate_model: Callable
    model_capabilities: Callable
    externalize_media: Callable


_ADMIN_SCHEMA = """
            CREATE TABLE IF NOT EXISTS admin_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS comfyui_instances (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, base_url TEXT NOT NULL,
                comfyui_token TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
                description TEXT NOT NULL DEFAULT '', auth_mode TEXT NOT NULL DEFAULT 'bearer',
                auth_username TEXT NOT NULL DEFAULT 'comfyui', proxy_url TEXT NOT NULL DEFAULT '',
                tls_verify INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS model_guides (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                system_prompt TEXT NOT NULL DEFAULT '', skills_json TEXT NOT NULL DEFAULT '[]',
                enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS llm_providers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'openai_compatible',
                base_url TEXT NOT NULL,
                chat_path TEXT NOT NULL DEFAULT '/chat/completions',
                api_key TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS video_models (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                workflow_path TEXT NOT NULL,
                workflows_json TEXT NOT NULL DEFAULT '[]',
                comfyui_url TEXT NOT NULL,
                comfyui_token TEXT NOT NULL DEFAULT '',
                output_node_id TEXT NOT NULL DEFAULT '7',
                context_ir_enabled INTEGER NOT NULL DEFAULT 0,
                ir_provider_id TEXT,
                system_prompt_id TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS prompt_skills (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS system_prompts (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                content TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS request_logs (
                id TEXT PRIMARY KEY,
                task_id TEXT,
                model_id TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'direct',
                input_json TEXT NOT NULL,
                normalized_json TEXT NOT NULL DEFAULT '{}',
                ir_json TEXT,
                output_json TEXT,
                status TEXT NOT NULL DEFAULT 'accepted',
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_request_logs_created_at ON request_logs(created_at DESC);
            CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '新会话',
                status TEXT NOT NULL DEFAULT 'regular',
                message_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_chat_sessions_updated_at ON chat_sessions(updated_at DESC);
            CREATE TABLE IF NOT EXISTS chat_messages (
                session_id TEXT NOT NULL,
                id TEXT NOT NULL,
                role TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                message_json TEXT NOT NULL,
                PRIMARY KEY (session_id, id),
                FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, created_at, id);
            CREATE TABLE IF NOT EXISTS media_understanding_cache (
                cache_key TEXT PRIMARY KEY,
                sha256 TEXT NOT NULL,
                kind TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                model TEXT NOT NULL,
                version TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_used_at TEXT NOT NULL,
                hit_count INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_media_understanding_cache_last_used
                ON media_understanding_cache(last_used_at DESC);
            """


def _upgrade_schema(connection):
    chat_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(chat_messages)")
    }
    if "retry_floor" not in chat_columns:
        connection.execute(
            "ALTER TABLE chat_messages ADD COLUMN retry_floor INTEGER NOT NULL DEFAULT 0"
        )
    request_columns = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(request_logs)").fetchall()
    }
    if "deleted" not in request_columns:
        connection.execute(
            "ALTER TABLE request_logs ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0"
        )
    columns = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(video_models)").fetchall()
    }
    if "execution_json" not in columns:
        connection.execute("ALTER TABLE video_models ADD COLUMN execution_json TEXT")
    if "comfyui_instance_id" not in columns:
        connection.execute(
            "ALTER TABLE video_models ADD COLUMN comfyui_instance_id TEXT"
        )
    if "ir_provider_ids_json" not in columns:
        connection.execute(
            "ALTER TABLE video_models ADD COLUMN ir_provider_ids_json TEXT NOT NULL DEFAULT '[]'"
        )
        connection.execute(
            "UPDATE video_models SET ir_provider_ids_json=json_array(ir_provider_id) WHERE ir_provider_id IS NOT NULL AND ir_provider_id != ''"
        )
    if "workflows_json" not in columns:
        connection.execute(
            "ALTER TABLE video_models ADD COLUMN workflows_json TEXT NOT NULL DEFAULT '[]'"
        )
        # Some early development databases already have the column but contain
        # the empty default. Repair those rows with the same Python path.
        legacy_rows = connection.execute(
            "SELECT * FROM video_models WHERE workflows_json IS NULL OR workflows_json = '' OR workflows_json = '[]'"
        ).fetchall()
        for legacy_row in legacy_rows:
            legacy = dict(legacy_row)
            connection.execute(
                "UPDATE video_models SET workflows_json = ? WHERE id = ?",
                (_json(normalise_workflows(None, legacy=legacy)), legacy["id"]),
            )
    instance_columns = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(comfyui_instances)").fetchall()
    }
    for name, definition in (
        ("auth_mode", "TEXT NOT NULL DEFAULT 'bearer'"),
        ("auth_username", "TEXT NOT NULL DEFAULT 'comfyui'"),
        ("proxy_url", "TEXT NOT NULL DEFAULT ''"),
        ("tls_verify", "INTEGER NOT NULL DEFAULT 1"),
        ("kind", "TEXT NOT NULL DEFAULT 'comfyui'"),
        ("resource_group", "TEXT NOT NULL DEFAULT ''"),
    ):
        if name not in instance_columns:
            connection.execute(
                f"ALTER TABLE comfyui_instances ADD COLUMN {name} {definition}"
            )


class AdminDatabase:
    # Request details are useful for troubleshooting, but retaining an
    # unbounded audit table turns every generation into permanent database
    # growth. Keep the newest entries; task/output files remain available from
    # their task directories independently of this index.
    DEFAULT_REQUEST_LOG_MAX_ENTRIES = 1000

    def __init__(
        self,
        path: Path,
        policy: AdminPolicy,
        request_log_max_entries: int = DEFAULT_REQUEST_LOG_MAX_ENTRIES,
    ):
        self.path = path
        self.policy = policy
        self._connection: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self.request_log_max_entries = max(1, int(request_log_max_entries))

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("AdminStore 尚未打开")
        return self._connection

    @staticmethod
    def _prune_request_logs(connection: sqlite3.Connection, maximum: int) -> None:
        connection.execute(
            """
            DELETE FROM request_logs
            WHERE deleted = 0 AND rowid IN (
                SELECT rowid FROM request_logs
                WHERE deleted = 0
                ORDER BY created_at DESC, rowid DESC
                LIMIT -1 OFFSET ?
            )
            """,
            (max(1, int(maximum)),),
        )

    def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            connection.executescript(_ADMIN_SCHEMA)
            with connection:
                _upgrade_schema(connection)
                self._prune_request_logs(connection, self.request_log_max_entries)
        except BaseException:
            connection.close()
            raise
        self._connection = connection

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

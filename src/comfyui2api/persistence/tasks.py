from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from comfyui2api.core.clock import utc_now

_JSON = dict[str, Any]
_TERMINAL_STATUSES = ("completed", "failed", "cancelled")


TaskStoreError = sqlite3.Error


class TaskStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None

    def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                object TEXT NOT NULL,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                model TEXT NOT NULL,
                prompt TEXT NOT NULL,
                seconds REAL NOT NULL,
                request_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                comfy_prompt_id TEXT,
                output_json TEXT,
                video_path TEXT,
                error_code TEXT,
                error_message TEXT,
                stage TEXT,
                cancel_requested_at TEXT,
                cancel_reason TEXT,
                cancel_json TEXT
            )
            """
        )
        connection.execute("""CREATE TABLE IF NOT EXISTS task_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
            at TEXT NOT NULL, status TEXT, stage TEXT, progress INTEGER, detail TEXT)""")
        connection.execute("CREATE INDEX IF NOT EXISTS task_events_task ON task_events(task_id, id)")
        self._ensure_columns(connection)
        connection.commit()
        self._connection = connection

    @staticmethod
    def _ensure_columns(connection: sqlite3.Connection) -> None:
        columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(tasks)").fetchall()
        }
        additions = {
            "upstream_job_id": "TEXT",
            "submission_state": "TEXT",
            "cancel_requested_at": "TEXT",
            "cancel_reason": "TEXT",
            "cancel_json": "TEXT",
            "version": "INTEGER NOT NULL DEFAULT 1",
            "deleted": "INTEGER NOT NULL DEFAULT 0",
        }
        for name, sql_type in additions.items():
            if name not in columns:
                connection.execute(f"ALTER TABLE tasks ADD COLUMN {name} {sql_type}")

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("TaskStore 尚未打开")
        return self._connection

    def create(self, task_id: str, request: _JSON) -> _JSON:
        now = utc_now()
        with self._lock, self.connection:
            self.connection.execute(
                """
                INSERT INTO tasks (
                    id, object, status, progress, model, prompt, seconds,
                    request_json, created_at, updated_at, stage
                ) VALUES (?, ?, 'queued', 0, ?, ?, ?, ?, ?, ?, 'queued')
                """,
                (
                    task_id,
                    request.get("media_type", "video"),
                    str(request["model"]),
                    str(request["prompt"]),
                    float(request.get("seconds", 0)),
                    json.dumps(request, ensure_ascii=False, separators=(",", ":")),
                    now,
                    now,
                ),
            )
            self._event(task_id)
        return self.get(task_id)

    def get(self, task_id: str) -> _JSON | None:
        with self._lock:
            row = self.connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row(row) if row else None

    def _event(self, task_id: str) -> None:
        row = self.connection.execute("SELECT status, stage, progress, updated_at, error_message FROM tasks WHERE id = ?", (task_id,)).fetchone()
        previous = self.connection.execute("SELECT status, stage FROM task_events WHERE task_id = ? ORDER BY id DESC LIMIT 1", (task_id,)).fetchone()
        if row and (not previous or (row["status"], row["stage"]) != (previous["status"], previous["stage"])):
            self.connection.execute("INSERT INTO task_events(task_id,at,status,stage,progress,detail) VALUES (?,?,?,?,?,?)",
                                    (task_id, row["updated_at"], row["status"], row["stage"], row["progress"], row["error_message"]))

    def events(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self.connection.execute("SELECT at,status,stage,progress,detail FROM task_events WHERE task_id = ? ORDER BY id", (task_id,)).fetchall()]

    def queued_ids(self) -> list[str]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT id FROM tasks WHERE status = 'queued' ORDER BY created_at"
            ).fetchall()
        return [str(row["id"]) for row in rows]

    def recover_in_progress(self) -> list[str]:
        with self._lock, self.connection:
            rows = self.connection.execute("SELECT * FROM tasks WHERE status IN ('in_progress', 'running', 'cancelling') AND deleted=0").fetchall()
            ids = []
            for row in rows:
                # Known upstream IDs resume polling; pre-submit work is safe to restart.
                # A cancellation stays pending until the upstream job is confirmed stopped.
                new_status = "cancelling" if row["status"] == "cancelling" else "queued"
                self.connection.execute("UPDATE tasks SET status=?, version=version+1, updated_at=? WHERE id=?", (new_status, utc_now(), row["id"]))
                ids.append(str(row["id"]))
            return ids

    def update(self, task_id: str, **fields: Any) -> _JSON:
        allowed = {
            "status", "progress", "updated_at", "started_at", "completed_at",
            "upstream_job_id", "submission_state", "comfy_prompt_id", "output_json", "video_path", "error_code",
            "error_message", "stage", "cancel_requested_at", "cancel_reason",
            "cancel_json", "request_json", "prompt", "deleted",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"不允许更新任务字段：{sorted(unknown)}")
        if not fields:
            result = self.get(task_id)
            if result is None:
                raise KeyError(task_id)
            return result
        fields = dict(fields)
        fields.setdefault("updated_at", utc_now())
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = list(fields.values()) + [task_id]
        with self._lock, self.connection:
            cursor = self.connection.execute(
                f"UPDATE tasks SET version = version + 1, {assignments} WHERE id = ?", values
            )
            if cursor.rowcount != 1:
                raise KeyError(task_id)
            self._event(task_id)
        result = self.get(task_id)
        if result is None:
            raise KeyError(task_id)
        return result

    def update_if_active(self, task_id: str, **fields: Any) -> _JSON | None:
        """Update a non-terminal task, returning None if cancellation won the race."""
        allowed = {
            "status", "progress", "updated_at", "started_at", "completed_at",
            "upstream_job_id", "submission_state", "comfy_prompt_id", "output_json", "video_path", "error_code",
            "error_message", "stage", "cancel_requested_at", "cancel_reason",
            "cancel_json", "request_json", "prompt",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"不允许更新任务字段：{sorted(unknown)}")
        fields = dict(fields)
        fields.setdefault("updated_at", utc_now())
        assignments = ", ".join(f"{name} = ?" for name in fields)
        placeholders = ", ".join("?" for _ in _TERMINAL_STATUSES)
        values = list(fields.values()) + [task_id, *_TERMINAL_STATUSES]
        with self._lock, self.connection:
            cursor = self.connection.execute(
                f"UPDATE tasks SET version = version + 1, {assignments} "
                f"WHERE id = ? AND status NOT IN ({placeholders}) AND status != 'cancelling'",
                values,
            )
            if cursor.rowcount == 1:
                self._event(task_id)
            if cursor.rowcount != 1:
                return None
            row = self.connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row(row) if row else None

    def retry_failed(
        self,
        task_id: str,
        *,
        request: _JSON,
        comfy_prompt_id: str | None,
        progress: int = 0,
    ) -> _JSON | None:
        """Atomically re-queue a failed task from its saved checkpoint."""
        now = utc_now()
        with self._lock, self.connection:
            cursor = self.connection.execute(
                """
                UPDATE tasks
                SET status = 'queued',
                    stage = 'queued',
                    progress = ?,
                    version = version + 1,
                    updated_at = ?,
                    completed_at = NULL,
                    cancel_requested_at = NULL, cancel_reason = NULL, cancel_json = NULL,
                    error_code = NULL,
                    error_message = NULL,
                    upstream_job_id = CASE WHEN submission_state = 'rejected' THEN NULL ELSE upstream_job_id END,
                    submission_state = CASE WHEN submission_state = 'rejected' THEN NULL ELSE submission_state END,
                    comfy_prompt_id = ?,
                    request_json = ?,
                    prompt = ?
                WHERE id = ? AND status = 'failed' AND deleted = 0
                """,
                (
                    int(progress),
                    now,
                    comfy_prompt_id,
                    json.dumps(request, ensure_ascii=False, separators=(",", ":")),
                    str(request.get("prompt") or ""),
                    task_id,
                ),
            )
            if cursor.rowcount != 1:
                return None
            self._event(task_id)
            row = self.connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row(row) if row else None

    def request_cancel(self, task_id: str, reason: str) -> tuple[_JSON | None, bool]:
        """Atomically cancel an active task. Terminal tasks are returned unchanged."""
        now = utc_now()
        placeholders = ", ".join("?" for _ in _TERMINAL_STATUSES)
        with self._lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            row = self.connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                return None, False
            if row["status"] == "cancelling" or str(row["status"]) in _TERMINAL_STATUSES:
                return self._row(row), False
            comfy_prompt_id = row["comfy_prompt_id"]
            stage = str(row["stage"] or "")
            if comfy_prompt_id:
                comfy_state = "cancelling"
            elif stage == "submitting":
                comfy_state = "submission_pending"
            else:
                comfy_state = "not_submitted"
            cancellation = {
                "requested_at": now,
                "reason": reason,
                "comfyui": {
                    "state": comfy_state,
                    **({"prompt_id": str(comfy_prompt_id)} if comfy_prompt_id else {}),
                },
            }
            if json.loads(row["request_json"]).get("backend_kind") == "tela":
                cancellation.pop("comfyui")
                cancellation["upstream"] = {"state": "pending", "job_id": row["upstream_job_id"]}
            cursor = self.connection.execute(
                f"""
                UPDATE tasks
                SET status = 'cancelling', version = version + 1,
                    cancel_requested_at = ?, cancel_reason = ?, cancel_json = ?,
                    completed_at = ?, updated_at = ?
                WHERE id = ? AND status NOT IN ({placeholders})
                """,
                (
                    now,
                    reason,
                    json.dumps(cancellation, ensure_ascii=False, separators=(",", ":")),
                    None,
                    now,
                    task_id,
                    *_TERMINAL_STATUSES,
                ),
            )
            self._event(task_id)
            updated = self.connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row(updated) if updated else None, cursor.rowcount == 1

    def _row(self, row: sqlite3.Row) -> _JSON:
        result = dict(row)
        # Keep the legacy in-process field usable by callers while the stored
        # value remains relative to the data directory. New API responses use
        # output asset paths and never expose this compatibility column.
        if result.get("video_path"):
            video_path = Path(str(result["video_path"]))
            if not video_path.is_absolute():
                result["video_path"] = str((self.path.parent / video_path).resolve())
        result["request"] = json.loads(result.pop("request_json"))
        raw_output = result.pop("output_json")
        result["output"] = json.loads(raw_output) if raw_output else None
        raw_cancel = result.pop("cancel_json")
        result["cancellation"] = json.loads(raw_cancel) if raw_cancel else None
        return result


    def list_tasks(self, *, limit: int = 50, before: tuple[str, str] | None = None,
                   media_type: str | None = None, status: str | None = None,
                   model: str | None = None, session_id: str | None = None,
                   client_id: str | None = None) -> list[_JSON]:
        conditions, args = ["deleted=0"], []
        for column, value in (("object", media_type), ("status", status), ("model", model)):
            if value:
                conditions.append(column + "=?")
                args.append(value)
        for key, value in (("session_id", session_id), ("client_id", client_id)):
            if value:
                conditions.append("json_extract(request_json, '$.metadata." + key + "')=?")
                args.append(value)
        if before:
            conditions.append("(created_at, id) < (?, ?)")
            args.extend(before)
        args.append(limit)
        with self._lock:
            rows = self.connection.execute("SELECT * FROM tasks WHERE " + " AND ".join(conditions) + " ORDER BY created_at DESC, id DESC LIMIT ?", args).fetchall()
        return [self._row(r) for r in rows]

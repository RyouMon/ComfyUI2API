from __future__ import annotations

import sqlite3
import uuid
from typing import Any
from urllib.parse import quote

from comfyui2api.core.audit import task_outputs
from comfyui2api.core.clock import utc_now
from comfyui2api.persistence.database import AdminDatabase
from comfyui2api.persistence.json_fields import decode_json as _decode_json
from comfyui2api.persistence.json_fields import encode_json as _json


class RequestLogs(AdminDatabase):
    def create_request_log(self, *, model_id: str, mode: str, input_data: Any, normalized: Any, ir: Any = None) -> str:
        log_id = "req_" + uuid.uuid4().hex
        now = utc_now()
        with self._lock, self.connection:
            self.connection.execute(
                "INSERT INTO request_logs (id,model_id,mode,input_json,normalized_json,ir_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (log_id, model_id, mode, _json(input_data), _json(normalized), _json(ir) if ir is not None else None, now, now),
            )
            self._prune_request_logs(self.connection, self.request_log_max_entries)
        return log_id

    def update_request_log(self, log_id: str, **fields: Any) -> None:
        allowed = {"task_id", "mode", "input_json", "normalized_json", "ir_json", "output_json", "status", "error_message"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"不允许更新日志字段：{sorted(unknown)}")
        fields = dict(fields)
        if "input_json" in fields and not isinstance(fields["input_json"], str):
            fields["input_json"] = _json(fields["input_json"])
        if "normalized_json" in fields and not isinstance(fields["normalized_json"], str):
            fields["normalized_json"] = _json(fields["normalized_json"])
        if "ir_json" in fields and fields["ir_json"] is not None and not isinstance(fields["ir_json"], str):
            fields["ir_json"] = _json(fields["ir_json"])
        if "output_json" in fields and fields["output_json"] is not None and not isinstance(fields["output_json"], str):
            fields["output_json"] = _json(fields["output_json"])
        fields["updated_at"] = utc_now()
        assignment = ", ".join(f"{name} = ?" for name in fields)
        with self._lock, self.connection:
            self.connection.execute(f"UPDATE request_logs SET {assignment} WHERE id = ?", [*fields.values(), log_id])

    @staticmethod
    def _decode_log_json(value: Any, default: Any = None) -> Any:
        return _decode_json(value, default)

    @staticmethod
    def _log_preview(row: sqlite3.Row) -> dict[str, Any] | None:
        if not row["task_status"] or row["task_deleted"]:
            return None
        task_id = row["task_id"]
        outputs = task_outputs(task_id, {
            "object": row["task_object"], "status": row["task_status"],
            "video_path": row["task_video_path"], "output": _decode_json(row["task_output_json"], None),
        })
        if not outputs:
            return None
        first = outputs[0]
        url = None
        if first["type"] in {"image", "video", "audio"}:
            url = f"/v1/tasks/{quote(task_id, safe='')}/outputs/{quote(first['id'], safe='')}?thumbnail=true"
        return {"type": first["type"], "url": url, "count": len(outputs)}

    @staticmethod
    def _log_summary(row: sqlite3.Row) -> dict[str, Any]:
        task_status = row["task_status"]
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "model_id": row["model_id"],
            "mode": row["mode"],
            "status": row["status"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "preview": RequestLogs._log_preview(row),
            "task": {
                "status": task_status,
                "progress": row["task_progress"],
                "stage": row["task_stage"],
                "error": {"code": row["task_error_code"], "message": row["task_error_message"]}
                if row["task_error_message"] else None,
            } if task_status else None,
        }

    def list_request_logs(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        """Return a compact list. Large input and IR JSON is loaded only on detail."""
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self.connection.execute(
                """
                SELECT r.id, r.task_id, r.model_id, r.mode, r.status, r.error_message,
                       r.created_at, r.updated_at,
                       t.status AS task_status, t.progress AS task_progress, t.stage AS task_stage,
                       t.object AS task_object, t.output_json AS task_output_json,
                       t.video_path AS task_video_path, t.deleted AS task_deleted,
                       t.error_code AS task_error_code, t.error_message AS task_error_message
                FROM request_logs r LEFT JOIN tasks t ON t.id = r.task_id
                WHERE r.deleted = 0
                ORDER BY r.created_at DESC LIMIT ? OFFSET ?
                """,
                (limit, max(0, offset)),
            ).fetchall()
        return [self._log_summary(row) for row in rows]

    def request_log_exports(self, log_ids: list[str]) -> list[dict[str, Any]]:
        """Return active request records selected for a downloadable archive."""
        if not log_ids:
            return []
        placeholders = ", ".join("?" for _ in log_ids)
        with self._lock:
            rows = self.connection.execute(
                f"""
                SELECT id, task_id, model_id, mode, status, error_message,
                       input_json, normalized_json, ir_json, output_json,
                       created_at, updated_at
                FROM request_logs
                WHERE deleted = 0 AND id IN ({placeholders})
                ORDER BY created_at ASC, rowid ASC
                """,
                log_ids,
            ).fetchall()
        return [
            {
                "id": row["id"],
                "task_id": row["task_id"],
                "model_id": row["model_id"],
                "mode": row["mode"],
                "status": row["status"],
                "error_message": row["error_message"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "input": self._decode_log_json(row["input_json"], {}),
                "normalized": self._decode_log_json(row["normalized_json"], {}),
                "context_ir": self._decode_log_json(row["ir_json"], None),
                "output": self._decode_log_json(row["output_json"], None),
            }
            for row in rows
        ]

    def delete_request_logs(self, log_ids: list[str]) -> list[dict[str, Any]]:
        """Permanently remove selected log rows while retaining task data and files."""
        if not log_ids:
            return []
        placeholders = ", ".join("?" for _ in log_ids)
        with self._lock:
            rows = self.connection.execute(
                f"SELECT id, task_id FROM request_logs WHERE id IN ({placeholders})",
                log_ids,
            ).fetchall()
            if rows:
                self.connection.execute(
                    f"DELETE FROM request_logs WHERE id IN ({placeholders})",
                    log_ids,
                )
                self.connection.commit()
        return [{"id": row["id"], "task_id": row["task_id"]} for row in rows]

    def get_request_log(self, log_id: str) -> dict[str, Any] | None:
        """Return the complete request audit record with its task state."""
        with self._lock:
            row = self.connection.execute(
                """
                SELECT r.*, t.id AS joined_task_id, t.object AS task_object, t.status AS task_status,
                       t.progress AS task_progress, t.model AS task_model, t.prompt AS task_prompt,
                       t.seconds AS task_seconds, t.request_json AS task_request_json,
                       t.created_at AS task_created_at, t.updated_at AS task_updated_at,
                       t.started_at AS task_started_at, t.completed_at AS task_completed_at,
                       t.comfy_prompt_id AS task_comfy_prompt_id, t.output_json AS task_output_json,
                       t.upstream_job_id AS task_upstream_job_id, t.submission_state AS task_submission_state,
                       t.video_path AS task_video_path, t.error_code AS task_error_code,
                       t.error_message AS task_error_message, t.stage AS task_stage,
                       t.cancel_json AS task_cancellation_json
                FROM request_logs r LEFT JOIN tasks t ON t.id = r.task_id
                WHERE r.id = ? AND r.deleted = 0
                """,
                (log_id,),
            ).fetchone()
        if row is None:
            return None
        result = {
            "id": row["id"],
            "task_id": row["task_id"],
            "model_id": row["model_id"],
            "mode": row["mode"],
            "status": row["status"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "input": self._decode_log_json(row["input_json"], {}),
            "normalized": self._decode_log_json(row["normalized_json"], {}),
            "context_ir": self._decode_log_json(row["ir_json"], None),
            "output": self._decode_log_json(row["output_json"], None),
        }
        if row["joined_task_id"]:
            result["task"] = {
                "id": row["joined_task_id"],
                "object": row["task_object"],
                "status": row["task_status"],
                "progress": row["task_progress"],
                "model": row["task_model"],
                "prompt": row["task_prompt"],
                "seconds": row["task_seconds"],
                "request": self._decode_log_json(row["task_request_json"], {}),
                "created_at": row["task_created_at"],
                "updated_at": row["task_updated_at"],
                "started_at": row["task_started_at"],
                "completed_at": row["task_completed_at"],
                "comfy_prompt_id": row["task_comfy_prompt_id"],
                "upstream_job_id": row["task_upstream_job_id"],
                "submission_state": row["task_submission_state"],
                "output": self._decode_log_json(row["task_output_json"], None),
                "video_path": row["task_video_path"],
                "error": {"code": row["task_error_code"], "message": row["task_error_message"]}
                if row["task_error_message"] else None,
                "stage": row["task_stage"],
                "cancellation": self._decode_log_json(row["task_cancellation_json"], None),
            }
        return result

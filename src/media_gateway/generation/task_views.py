"""Shared progress rules and the compatibility representation for video clients."""
from typing import Any

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


def reported_progress(row: dict[str, Any]) -> int | None:
    """Expose a percentage only after a measured value or terminal result exists."""
    value = row.get("progress")
    if value is None:
        return None
    if row.get("status") not in TERMINAL_STATUSES and int(value) <= 0:
        return None
    return int(value)


def task_payload(row: dict[str, Any]) -> dict[str, Any]:
    result = {
        "id": row["id"],
        "object": row["object"],
        "model": row["model"],
        "status": row["status"],
        "progress": reported_progress(row),
        "seconds": row["seconds"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "stage": row["stage"],
        "request_log_id": (row.get("request") or {}).get("request_log_id"),
    }
    if row.get("cancellation"):
        result["cancellation"] = row["cancellation"]
    if row.get("status") == "completed":
        result["video_url"] = f"/v1/videos/{row['id']}/content"
        result["output"] = row.get("output")
    elif row.get("status") == "failed":
        result["error"] = {
            "code": row.get("error_code") or "VIDEO_GENERATION_FAILED",
            "message": row.get("error_message") or "视频生成失败",
        }
    return result

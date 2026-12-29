"""Task visibility for HTTP consumers. Idempotency checks still need tombstones."""
from typing import Any

from fastapi import HTTPException, Request

from ..auth import require_auth


def get_row(request: Request, task_id: str, *, video_only: bool = False) -> dict[str, Any]:
    require_auth(request)
    row = request.app.state.manager.get(task_id)
    if row and not row.get("deleted") and (not video_only or row["object"] == "video"):
        return row
    if video_only:
        # Keep the original video endpoints' HTTP_404 error envelope.
        raise HTTPException(404, detail="视频任务不存在")
    raise HTTPException(404, detail={"code": "TASK_NOT_FOUND", "message": "任务不存在或已删除"})

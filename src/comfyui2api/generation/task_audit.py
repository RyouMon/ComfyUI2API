"""Best-effort audit updates after acceptance. TaskStore owns the durable state."""
from __future__ import annotations

import logging
from typing import Any

from comfyui2api.core.audit import safe_json
from comfyui2api.persistence.admin import AdminRepository

logger = logging.getLogger(__name__)


def _update(admin: AdminRepository | None, task_id: str, request: dict[str, Any], **fields: Any) -> None:
    log_id = request.get("request_log_id")
    if not admin or not log_id:
        return
    try:
        for key in ("normalized_json", "input_json"):
            if key in fields:
                fields[key] = safe_json(fields[key])
        # Even if the first update failed, later writes can restore the link.
        admin.update_request_log(log_id, task_id=task_id, **fields)
    except Exception as exc:
        # Never propagate a secondary audit failure to the worker. Exception
        # messages may contain unredacted request data, so log only the type.
        logger.warning(
            "Request log update failed task=%s log=%s error=%s",
            task_id, log_id, type(exc).__name__,
        )


def queued(admin: AdminRepository | None, row: dict[str, Any]) -> None:
    request = row["request"]
    fields = {"status": "queued", "error_message": None, "normalized_json": request}
    if request.get("original_request") is not None:
        fields["input_json"] = request["original_request"]
    _update(admin, row["id"], request, **fields)


def prepared(
    admin: AdminRepository | None, task_id: str, request: dict[str, Any], *, ir: dict[str, Any] | None = None,
) -> None:
    fields = {"normalized_json": request}
    if ir is not None:
        fields["ir_json"] = ir
    _update(admin, task_id, request, **fields)


def status(admin: AdminRepository | None, row: dict[str, Any]) -> None:
    _update(
        admin,
        row["id"],
        row["request"],
        status=row["status"],
        error_message=row.get("error_message"),
        output_json=row.get("output"),
    )

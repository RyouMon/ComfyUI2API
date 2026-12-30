"""Decide which durable results and upstream work a retry can reuse."""
from __future__ import annotations

from typing import Any

from comfyui2api.core.clock import utc_now

_DEFINITIVE_COMFY_FAILURES = {
    "COMFYUI_JOB_FAILED",
    "COMFYUI_VALIDATION",
    "COMFYUI_NO_OUTPUT",
    "OUTPUT_DIMENSION_MISMATCH",
    "OUTPUT_COUNT_MISMATCH",
}


def _first_text(content: list[Any]) -> str:
    for item in content:
        if isinstance(item, dict) and item.get("type") == "text":
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                return text.strip()
    return ""


def _original_prompt(request: dict[str, Any]) -> str:
    prompt = request.get("original_prompt")
    if isinstance(prompt, str) and prompt.strip():
        return prompt.strip()
    original = request.get("original_request")
    if isinstance(original, dict):
        prompt = original.get("prompt")
        if isinstance(prompt, str) and prompt.strip():
            return prompt.strip()
        text = _first_text(original.get("content") or [])
        if text:
            return text
    return str(request.get("prompt") or "").strip()


def _reset_understanding(request: dict[str, Any]) -> None:
    request["context_ir_completed"] = False
    request["prompt"] = _original_prompt(request)
    chunks = request.get("video_chunks")
    if isinstance(chunks, list):
        for chunk in chunks:
            if isinstance(chunk, dict):
                chunk["output_path"] = None
    if request.get("requested_ratio") == "auto" and (request.get("auto_ratio_source") or {}).get("kind") == "context_ir":
        request["ratio_resolved"] = False
        request["ratio"] = "auto"


def _resume_progress(request: dict, row: dict) -> int:
    kind = request.get("media_type", row["object"])
    chunks = request.get("video_chunks")
    if kind == "video" and isinstance(chunks, list) and chunks:
        done = sum(1 for item in chunks if isinstance(item, dict) and item.get("output_path"))
        return int(done / len(chunks) * 95)
    count = request.get("n", 1) if kind == "image" else 1
    assets = (row.get("output") or {}).get("assets", [])
    return int(len(assets) / max(1, count) * 100) if assets else 0


def prepare_retry(request: dict, row: dict, *, refresh_media_understanding: bool) -> tuple[str | None, int]:
    """Update the request copy and return its candidate prompt ID and progress."""
    request["refresh_media_understanding"] = bool(refresh_media_understanding)
    pid = row.get("comfy_prompt_id")
    if refresh_media_understanding:
        _reset_understanding(request)
        pid = None
    elif row.get("error_code") in _DEFINITIVE_COMFY_FAILURES:
        pid = None

    if pid:
        request["verify_comfy_prompt_id"] = True
        if row.get("error_code") == "CANCEL_UNCONFIRMED":
            request["accepted_prompt_id"] = pid
    else:
        request.pop("verify_comfy_prompt_id", None)
    request["retry_count"] = int(request.get("retry_count") or 0) + 1
    request["retried_at"] = utc_now()
    return pid or None, _resume_progress(request, row)

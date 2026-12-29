"""Shared chat-session persistence helpers.

Chat messages are JSON records, but composer attachments can contain large
data URLs.  Keep those bytes beside the database and retain only relative file
references in the stored message JSON.  The API turns those references into
authenticated URLs when returning a session to the browser.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from .config import Settings
from .media import externalize_inline_media


_TERMINAL = ("completed", "failed", "cancelled")


def _custom(message: dict[str, Any]) -> dict[str, Any]:
    metadata = message.get("metadata")
    custom = metadata.get("custom") if isinstance(metadata, dict) else None
    return custom if isinstance(custom, dict) else {}


def _task_version(custom: dict[str, Any]) -> int | None:
    version = custom.get("version")
    return version if type(version) is int and version >= 0 else None


def _with_stop(message: dict[str, Any]) -> dict[str, Any]:
    metadata = message.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    custom = {**_custom(message), "cancelRequested": True}
    return {**message, "metadata": {**metadata, "custom": custom}}


def _is_retry(old: dict[str, Any], new: dict[str, Any]) -> bool:
    # Retry advances the same task. Legacy snapshots may have no version yet.
    task_id = old.get("taskId")
    if old.get("status") != "failed" or not task_id or task_id != new.get("taskId"):
        return False
    before, after = _task_version(old), _task_version(new)
    return after is not None and (before is None or after > before)


def _is_stale_snapshot(old: dict[str, Any], new: dict[str, Any]) -> bool:
    if old.get("taskId") and not new.get("taskId"):
        return True
    before, after = _task_version(old), _task_version(new)
    return before is not None and (after is None or after < before)


def merge_chat_message(current: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """Merge a full-message PATCH with the persisted task snapshot inside the write transaction."""
    if current.get("role") != "assistant":
        return incoming
    old, new = _custom(current), _custom(incoming)
    task_id, next_id = old.get("taskId"), new.get("taskId")
    if task_id and next_id and task_id != next_id:
        return current

    status, next_status = old.get("status"), new.get("status")
    retry = _is_retry(old, new)
    if status in _TERMINAL and status != next_status and not retry:
        return current

    if _is_stale_snapshot(old, new):
        # A stop can race with acceptance or progress in another tab. Keep
        # the intent only, never the stale snapshot or an old failed attempt.
        if new.get("cancelRequested") is True and status not in _TERMINAL and next_status not in _TERMINAL:
            return _with_stop(current)
        return current
    if old.get("cancelRequested") is True and not retry:
        return _with_stop(incoming)
    return incoming


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(value)).strip("._") or "item"


def chat_media_task_id(session_id: str, message_id: str) -> str:
    return f"chat_{_safe_id(session_id)}_{_safe_id(message_id)}"


def externalize_chat_message(message: dict[str, Any], settings: Settings, session_id: str) -> dict[str, Any]:
    message_id = str(message.get("id") or "message")
    return externalize_inline_media(
        copy.deepcopy(message),
        settings,
        chat_media_task_id(session_id, message_id),
    )


def _chat_media_url(session_id: str, message_id: str, path: str) -> str:
    return (
        f"/admin/chat/sessions/{quote(str(session_id), safe='')}"
        f"/messages/{quote(str(message_id), safe='')}/media/{quote(path, safe='/')}"
    )


def public_chat_message(message: dict[str, Any], session_id: str) -> dict[str, Any]:
    """Replace internal file references with same-origin API URLs."""

    message_id = str(message.get("id") or "message")

    def replace(value: Any) -> Any:
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            if value.get("type") == "file" and value.get("path"):
                result = _chat_media_url(session_id, message_id, str(value["path"]))
                return result
            return {key: replace(item) for key, item in value.items()}
        return value

    return replace(copy.deepcopy(message))


def restore_chat_media_references(
    message: dict[str, Any],
    current: dict[str, Any],
    session_id: str,
) -> dict[str, Any]:
    """Turn URLs from a previous public response back into stored refs."""

    message_id = str(current.get("id") or message.get("id") or "message")
    by_url = {
        _chat_media_url(session_id, message_id, str(reference["path"])): copy.deepcopy(reference)
        for reference in _media_references(current)
    }

    def replace(value: Any) -> Any:
        if isinstance(value, str) and value in by_url:
            return by_url[value]
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            return {key: replace(item) for key, item in value.items()}
        return value

    return replace(copy.deepcopy(message))


def _media_references(value: Any) -> Iterable[dict[str, str]]:
    if isinstance(value, list):
        for item in value:
            yield from _media_references(item)
    elif isinstance(value, dict):
        if value.get("type") == "file" and value.get("path"):
            yield value
        else:
            for item in value.values():
                yield from _media_references(item)


def chat_media_path(
    message: dict[str, Any],
    settings: Settings,
    session_id: str,
    message_id: str,
    artifact: str,
) -> Path | None:
    """Resolve a referenced chat attachment while preventing path traversal."""

    relative = Path(str(artifact))
    root = settings.data_dir / "tasks" / chat_media_task_id(session_id, message_id)
    path = (root / relative).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        return None
    referenced = {str(item.get("path")) for item in _media_references(message)}
    if relative.as_posix() not in referenced or not path.is_file():
        return None
    return path

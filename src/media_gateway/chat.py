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

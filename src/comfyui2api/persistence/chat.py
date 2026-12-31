"""Shared chat-session persistence helpers.

Chat messages are JSON records, but composer attachments can contain large
data URLs.  Keep those bytes beside the database and retain only relative file
references in the stored message JSON.  The API turns those references into
authenticated URLs when returning a session to the browser.
"""

from __future__ import annotations

import copy
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from comfyui2api.core.clock import utc_now
from comfyui2api.core.config import Settings
from comfyui2api.persistence.database import AdminDatabase
from comfyui2api.persistence.json_fields import decode_json as _decode_json
from comfyui2api.persistence.json_fields import encode_json as _json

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


def retry_floor(current: dict, candidate: dict, previous: int) -> int:
    old, new = _custom(current), _custom(candidate)
    if _is_retry(old, new):
        failed_at = _task_version(old)
        return (
            failed_at + 1 if failed_at is not None else _task_version(new) or previous
        )
    return previous


def _older_stop(custom: dict, floor: int) -> bool:
    if not floor or not custom.get("cancelRequested"):
        return False
    version = custom.get("cancelRequestedVersion", _task_version(custom))
    return type(version) is not int or version < floor


def merge_chat_message(
    current: dict[str, Any], incoming: dict[str, Any], floor: int = 0
) -> dict[str, Any]:
    """Merge a full-message PATCH with the persisted task snapshot inside the write transaction."""
    if current.get("role") != "assistant":
        return incoming
    old, new = _custom(current), _custom(incoming)
    if _older_stop(new, floor):
        return current
    task_id, next_id = old.get("taskId"), new.get("taskId")
    if task_id and next_id and task_id != next_id:
        return current

    status, next_status = old.get("status"), new.get("status")
    retry = _is_retry(old, new)
    if status in _TERMINAL and status != next_status and not retry:
        return current

    return _merge_progress(current, incoming, old, new, retry)


def _merge_progress(current, incoming, old, new, retry):
    status, next_status = old.get("status"), new.get("status")
    next_id = new.get("taskId")
    if _is_stale_snapshot(old, new):
        # A stop can race with acceptance or progress in another tab. Keep
        # the intent only, never the stale snapshot or an old failed attempt.
        if (
            new.get("cancelRequested") is True
            and status not in _TERMINAL
            and next_status not in _TERMINAL
        ):
            return _with_stop(current)
        return current
    if (
        not next_id
        and "submissionStartedAt" in old
        and "submissionStartedAt" not in new
    ):
        # The owner may be awaiting the 202 while another tab only knows "creating".
        return _with_stop(current) if new.get("cancelRequested") else current
    if old.get("cancelRequested") is True and not retry:
        return _with_stop(incoming)
    return incoming


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(value)).strip("._") or "item"


def chat_media_task_id(session_id: str, message_id: str) -> str:
    return f"chat_{_safe_id(session_id)}_{_safe_id(message_id)}"


def externalize_chat_message(
    message, settings, session_id, externalize_inline_media
) -> dict[str, Any]:
    message_id = str(message.get("id") or "message")
    return externalize_inline_media(
        copy.deepcopy(message),
        settings,
        chat_media_task_id(session_id, message_id),
        fingerprint=True,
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
            part = {key: replace(item) for key, item in value.items()}
            # Keep the original URL for generation, download and PATCH. Only the
            # view needs to recognize copies saved under different message IDs.
            media = value.get("image") or value.get("data")
            if isinstance(media, dict) and media.get("type") == "file" and media.get("sha256"):
                part["mediaSha256"] = media["sha256"]
            return part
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
        _chat_media_url(session_id, message_id, str(reference["path"])): copy.deepcopy(
            reference
        )
        for reference in _media_references(current)
    }

    def replace(value: Any) -> Any:
        if isinstance(value, str) and value in by_url:
            return by_url[value]
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            part = {key: replace(item) for key, item in value.items()}
            if part.get("type") in ("image", "file"):
                part.pop("mediaSha256", None)
            return part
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


def _chat_title(user: dict) -> str:
    title = (
        " ".join(
            str(part.get("text") or "").strip()
            for part in user.get("content", [])
            if isinstance(part, dict) and part.get("type") == "text"
        ).strip()[:60]
        or "素材生成"
    )
    return title


class ChatRepository(AdminDatabase):
    @staticmethod
    def _chat_thread(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "status": row["status"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "messageIds": _decode_json(row["message_ids_json"], []),
            "deleted": bool(row["deleted"]),
        }

    @staticmethod
    def _chat_message(row: sqlite3.Row) -> dict[str, Any]:
        value = _decode_json(row["message_json"], {})
        if not isinstance(value, dict):
            value = {}
        value.setdefault("id", row["id"])
        value.setdefault("threadId", row["session_id"])
        value.setdefault("role", row["role"])
        value.setdefault("createdAt", row["created_at"])
        return value

    def chat_state(self, settings: Settings) -> dict[str, list[dict[str, Any]]]:
        """Return all active sessions and their messages for the single operator."""

        with self._lock:
            session_rows = self.connection.execute(
                "SELECT * FROM chat_sessions WHERE deleted = 0 ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            message_rows = self.connection.execute(
                "SELECT * FROM chat_messages ORDER BY created_at ASC, id ASC"
            ).fetchall()
        threads = [self._chat_thread(row) for row in session_rows]
        active = {thread["id"] for thread in threads}
        grouped: dict[str, list[dict[str, Any]]] = {
            thread_id: [] for thread_id in active
        }
        for row in message_rows:
            if row["session_id"] in grouped:
                grouped[row["session_id"]].append(
                    public_chat_message(self._chat_message(row), str(row["session_id"]))
                )
        messages = [message for thread in threads for message in grouped[thread["id"]]]
        return {"threads": threads, "messages": messages}

    def _chat_public_message(
        self, session_id: str, message_id: str, settings: Settings
    ) -> dict[str, Any] | None:

        row = self.connection.execute(
            "SELECT * FROM chat_messages WHERE session_id = ? AND id = ?",
            (session_id, message_id),
        ).fetchone()
        if row is None:
            return None
        return public_chat_message(self._chat_message(row), session_id)

    def append_chat_pair(
        self,
        session_id: str,
        user: dict[str, Any],
        assistant: dict[str, Any],
        settings: Settings,
    ) -> dict[str, Any]:
        """Atomically append a user/assistant pair, safe for concurrent devices."""

        session_id = str(session_id).strip()
        if not session_id:
            raise ValueError("会话 ID 不能为空")
        if not isinstance(user, dict) or not isinstance(assistant, dict):
            raise ValueError("会话消息必须是对象")
        user = externalize_chat_message(
            user, settings, session_id, self.policy.externalize_media
        )
        assistant = externalize_chat_message(
            assistant, settings, session_id, self.policy.externalize_media
        )
        if (
            str(user.get("threadId") or session_id) != session_id
            or str(assistant.get("threadId") or session_id) != session_id
        ):
            raise ValueError("消息所属会话不一致")
        user["threadId"] = assistant["threadId"] = session_id
        user_id, assistant_id = (
            str(user.get("id") or ""),
            str(assistant.get("id") or ""),
        )
        if not user_id or not assistant_id or user_id == assistant_id:
            raise ValueError("会话消息 ID 无效")
        now = utc_now()
        title = _chat_title(user)
        return self._append_pair(session_id, title, user, assistant, settings, now)

    def _append_pair(self, session_id, title, user, assistant, settings, now):
        user_id, assistant_id = user["id"], assistant["id"]
        with self._lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            message_ids = self._session_ids(session_id, title, now)
            existing_ids = set(str(value) for value in message_ids)
            if user_id in existing_ids or assistant_id in existing_ids:
                current = self._chat_public_message(session_id, assistant_id, settings)
                if current is None:
                    current = self._chat_public_message(session_id, user_id, settings)
                return current or assistant
            for message in (user, assistant):
                message_id = str(message["id"])
                self.connection.execute(
                    "INSERT INTO chat_messages (session_id,id,role,created_at,updated_at,message_json) VALUES (?,?,?,?,?,?)",
                    (
                        session_id,
                        message_id,
                        str(message.get("role") or "assistant"),
                        str(message.get("createdAt") or now),
                        now,
                        _json(message),
                    ),
                )
                message_ids.append(message_id)
            self.connection.execute(
                "UPDATE chat_sessions SET title = CASE WHEN title = '新会话' THEN ? ELSE title END, message_ids_json = ?, updated_at = ? WHERE id = ?",
                (title, _json(message_ids), now, session_id),
            )
        return public_chat_message(assistant, session_id)

    def _session_ids(self, session_id, title, now):
        session = self.connection.execute(
            "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if session is not None and session["deleted"]:
            raise ValueError("会话已删除")
        if session is None:
            message_ids = []
            self.connection.execute(
                "INSERT INTO chat_sessions (id,title,status,message_ids_json,created_at,updated_at,deleted) VALUES (?,?,?,?,?,?,0)",
                (session_id, title, "regular", "[]", now, now),
            )
        else:
            message_ids = _decode_json(session["message_ids_json"], [])
            if not isinstance(message_ids, list):
                message_ids = []
        return message_ids

    def update_chat_message(
        self,
        session_id: str,
        message_id: str,
        message: dict[str, Any],
        settings: Settings,
    ) -> dict[str, Any] | None:

        if not isinstance(message, dict):
            raise ValueError("会话消息必须是对象")
        with self._lock, self.connection:
            # Reserve the writer before reading, including for other processes
            # whose AdminStore instances do not share this Python lock.
            self.connection.execute("BEGIN IMMEDIATE")
            current_row = self.connection.execute(
                "SELECT m.* FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id "
                "WHERE m.session_id = ? AND m.id = ? AND s.deleted = 0",
                (session_id, message_id),
            ).fetchone()
            if current_row is None:
                return None
            current = self._chat_message(current_row)
            floor = current_row["retry_floor"]
            candidate = merge_chat_message(current, message, floor)
            floor = retry_floor(current, candidate, floor)
            if candidate == current:
                return public_chat_message(current, session_id)
            candidate = {**candidate, "threadId": session_id, "id": message_id}
            message = restore_chat_media_references(candidate, current, session_id)
            message = externalize_chat_message(
                message, settings, session_id, self.policy.externalize_media
            )
            now = utc_now()
            self.connection.execute(
                "UPDATE chat_messages SET retry_floor = ?, role = ?, updated_at = ?, message_json = ? WHERE session_id = ? AND id = ?",
                (
                    floor,
                    str(message.get("role") or "assistant"),
                    now,
                    _json(message),
                    session_id,
                    message_id,
                ),
            )
            self.connection.execute(
                "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        return public_chat_message(message, session_id)

    def update_chat_thread(
        self, session_id: str, patch: dict[str, Any]
    ) -> dict[str, Any] | None:
        allowed = {"title", "status", "deleted"}
        unknown = set(patch) - allowed
        if unknown:
            raise ValueError(f"不允许更新会话字段：{sorted(unknown)}")
        values = {key: patch[key] for key in allowed if key in patch}
        if "title" in values:
            values["title"] = str(values["title"]).strip()[:120] or "新会话"
        if "status" in values and values["status"] not in {"regular", "archived"}:
            raise ValueError("会话状态无效")
        if "deleted" in values:
            values["deleted"] = int(bool(values["deleted"]))
        if not values:
            values["updated_at"] = utc_now()
        else:
            values["updated_at"] = utc_now()
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._lock, self.connection:
            cursor = self.connection.execute(
                f"UPDATE chat_sessions SET {assignments} WHERE id = ?",
                [*values.values(), session_id],
            )
            if cursor.rowcount != 1:
                return None
            row = self.connection.execute(
                "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return self._chat_thread(row) if row else None

    def chat_media_path(
        self, session_id: str, message_id: str, artifact: str, settings: Settings
    ) -> Path | None:

        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM chat_messages WHERE session_id = ? AND id = ?",
                (session_id, message_id),
            ).fetchone()
        if row is None:
            return None
        return chat_media_path(
            self._chat_message(row), settings, session_id, message_id, artifact
        )

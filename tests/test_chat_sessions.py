from __future__ import annotations

import base64
import json
import sqlite3

import httpx
from fastapi.testclient import TestClient

from media_gateway.admin_store import AdminStore
from media_gateway.chat import chat_media_task_id
from media_gateway.main import create_app
from test_gateway import PNG_BYTES, make_settings


def test_chat_sessions_are_shared_and_media_stays_on_disk(tmp_path):
    settings = make_settings(tmp_path)
    settings.ensure_directories()
    store = AdminStore(settings.db_path)
    store.open()
    try:
        data_url = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
        user = {
            "id": "user-1",
            "threadId": "chat-shared",
            "role": "user",
            "createdAt": "2026-11-15T00:00:00Z",
            "content": [{"type": "image", "image": data_url, "filename": "ref.png"}],
            "attachments": [{"id": "asset-1", "type": "image", "name": "ref.png", "content": [{"type": "image", "image": data_url}]}],
            "metadata": {"custom": {}},
        }
        assistant = {
            "id": "assistant-1",
            "threadId": "chat-shared",
            "role": "assistant",
            "createdAt": "2026-11-15T00:00:01Z",
            "content": [{"type": "text", "text": "正在提交生成请求…"}],
            "metadata": {"custom": {"status": "creating"}},
        }

        store.append_chat_pair("chat-shared", user, assistant, settings)
        raw = store.connection.execute(
            "SELECT message_json FROM chat_messages ORDER BY id"
        ).fetchall()
        assert all("data:image/" not in row[0] and "base64," not in row[0] for row in raw)
        stored = json.loads(
            store.connection.execute(
                "SELECT message_json FROM chat_messages WHERE id = 'assistant-1'"
            ).fetchone()[0]
        )
        assert stored["content"][0]["text"] == "正在提交生成请求…"
        stored_user = json.loads(
            store.connection.execute(
                "SELECT message_json FROM chat_messages WHERE id = 'user-1'"
            ).fetchone()[0]
        )
        reference = stored_user["content"][0]["image"]
        assert reference["type"] == "file"
        assert reference["path"].startswith("inputs/")
        media_path = settings.task_dir(chat_media_task_id("chat-shared", "user-1")) / reference["path"]
        assert media_path.read_bytes() == PNG_BYTES

        state = store.chat_state(settings)
        assert [thread["id"] for thread in state["threads"]] == ["chat-shared"]
        public_user = state["messages"][0]
        assert public_user["content"][0]["image"].startswith("/admin/chat/sessions/")

        updated = {**public_user, "metadata": {"custom": {"edited": True}}}
        store.update_chat_message("chat-shared", "user-1", updated, settings)
        stored_again = json.loads(
            store.connection.execute(
                "SELECT message_json FROM chat_messages WHERE id = 'user-1'"
            ).fetchone()[0]
        )
        assert stored_again["content"][0]["image"]["type"] == "file"
        assert "edited" in stored_again["metadata"]["custom"]
    finally:
        store.close()


def test_chat_session_api_is_shared_across_reads(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings, httpx.MockTransport(lambda request: httpx.Response(404, request=request)))
    data_url = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
    user = {
        "id": "user-api",
        "threadId": "chat-api",
        "role": "user",
        "createdAt": "2026-11-15T00:00:00Z",
        "content": [{"type": "image", "image": data_url, "filename": "api.png"}],
        "metadata": {"custom": {}},
    }
    assistant = {
        "id": "assistant-api",
        "threadId": "chat-api",
        "role": "assistant",
        "createdAt": "2026-11-15T00:00:01Z",
        "content": [{"type": "text", "text": "已接收"}],
        "metadata": {"custom": {"status": "creating"}},
    }
    with TestClient(app) as client:
        response = client.post(
            "/admin/chat/sessions/chat-api/messages/pair",
            json={"user": user, "assistant": assistant},
        )
        assert response.status_code == 200, response.text
        state = client.get("/admin/chat/state").json()
        assert state["threads"][0]["id"] == "chat-api"
        media_url = state["messages"][0]["content"][0]["image"]
        media = client.get(media_url)
        assert media.status_code == 200
        assert media.content == PNG_BYTES
        assert client.patch(
            "/admin/chat/sessions/chat-api/messages/assistant-api",
            json={"message": {**assistant, "metadata": {"custom": {"status": "completed"}}}},
        ).status_code == 200

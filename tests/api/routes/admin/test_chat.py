from __future__ import annotations

import base64

import httpx
from fastapi.testclient import TestClient

from comfyui2api.main import create_app
from tests.support.factories import PNG_BYTES
from tests.support.settings import make_settings


def test_should_return_shared_state_when_session_is_read_again(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(
        settings,
        httpx.MockTransport(lambda request: httpx.Response(404, request=request)),
    )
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
        assert (
            client.patch(
                "/admin/chat/sessions/chat-api/messages/assistant-api",
                json={
                    "message": {
                        **assistant,
                        "metadata": {"custom": {"status": "completed"}},
                    }
                },
            ).status_code
            == 200
        )

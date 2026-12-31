from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import replace

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from comfyui2api.main import create_app
from tests.support.factories import PNG_BYTES
from tests.support.settings import make_settings


def test_should_identify_copies_when_messages_share_an_attachment(tmp_path):
    settings = replace(make_settings(tmp_path), auth_password="picture-test")
    app = create_app(settings, httpx.MockTransport(lambda _: httpx.Response(404)))
    upload = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
    with TestClient(app) as client:
        assert client.post("/auth/login", json={"password": settings.auth_password}).is_success
        for index in (1, 2):
            part = {"type": "image", "image": upload, "filename": f"{index}.png"}
            pair = {
                "user": {"role": "user", "id": f"user{index}", "attachments": [{"content": [part]}]},
                "assistant": {"role": "assistant", "id": f"reply{index}"},
            }
            assert client.post("/admin/chat/sessions/test/messages/pair", json=pair).is_success
        messages = client.get("/admin/chat/state").json()["messages"]
        first, second = [m["attachments"][0]["content"][0] for m in messages if m["role"] == "user"]
        assert first["image"] != second["image"]
        digest = hashlib.sha256(PNG_BYTES).hexdigest()
        assert first["mediaSha256"] == second["mediaSha256"] == digest
        original = first["image"]
        head = client.head(original)
        assert not head.content and head.headers["X-Media-SHA256"] == digest
        preview = original + "?preview=attachment"
        response = client.get(preview)
        assert response.headers["content-type"] == "image/webp"
        with Image.open(io.BytesIO(response.content)) as image:
            assert image.size == (64, 64)
        assert client.get(original).content == PNG_BYTES
        assert client.get(original + ".unreferenced?preview=attachment").status_code == 404
        headers = {"If-None-Match": response.headers["etag"]}
        assert client.get(preview, headers=headers).status_code == 304
        client.cookies.clear()
        assert client.get(preview, headers=headers).status_code == 401
        assert client.head(original).status_code == 401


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

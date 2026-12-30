from __future__ import annotations

import asyncio
import base64
import tempfile
import unittest
from pathlib import Path

import httpx

from comfyui2api.main import create_app
from tests.support.factories import PNG_BYTES
from tests.support.fakes.comfyui import MockComfy
from tests.support.settings import make_settings


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_should_serve_content_when_video_generation_completes(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            app = create_app(settings, comfy_transport=httpx.MockTransport(mock))
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://gateway"
                ) as client:
                    response = await client.post(
                        "/v1/videos/generations",
                        headers={"Idempotency-Key": "video-api-test"},
                        json={
                            "model": "minimaxh3",
                            "content": [
                                {"type": "text", "text": "api test"},
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": "data:image/png;base64,"
                                        + base64.b64encode(PNG_BYTES).decode()
                                    },
                                    "role": "reference_image",
                                },
                            ],
                            "duration": 1,
                            "resolution": "360P",
                        },
                    )
                    self.assertEqual(response.status_code, 202, response.text)
                    task_id = response.json()["id"]
                    deadline = asyncio.get_running_loop().time() + 10
                    state = None
                    while asyncio.get_running_loop().time() < deadline:
                        state = (await client.get(f"/v1/videos/{task_id}")).json()
                        if state["status"] in {"completed", "failed"}:
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(state["status"], "completed")
                    content = await client.get(f"/v1/videos/{task_id}/content")
                    self.assertEqual(content.status_code, 200)
                    self.assertEqual(content.content, b"MOCK-MP4")

    async def test_should_return_404_when_cancelling_unknown_task(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            app = create_app(settings, comfy_transport=httpx.MockTransport(mock))
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://gateway"
                ) as client:
                    response = await client.post("/v1/videos/vid_missing/cancel")
                    self.assertEqual(response.status_code, 404)


import time

from tests.support.factories import body


def test_should_target_explicit_cancel_when_subscriber_disconnects(service):
    client, backend, app = service
    backend.block = True
    one = client.post(
        "/v1/images/generations", json=body(), headers={"Idempotency-Key": "active"}
    ).json()["id"]
    for _ in range(100):
        if backend.jobs:
            break
        time.sleep(0.02)
    two = client.post(
        "/v1/images/generations", json=body(), headers={"Idempotency-Key": "queued"}
    ).json()["id"]
    for _ in range(3):
        client.get("/v1/tasks/" + one + "/details")
    assert client.get("/v1/tasks/" + one).json()["status"] == "running"
    assert not backend.cancelled
    assert client.delete("/v1/tasks/" + one).status_code == 409
    assert client.post("/v1/tasks/" + two + "/cancel").json()["status"] == "cancelled"
    assert not backend.cancelled
    result = client.post("/v1/tasks/" + one + "/cancel")
    assert result.json()["status"] == "cancelled", result.text
    assert backend.cancelled == list(backend.jobs)

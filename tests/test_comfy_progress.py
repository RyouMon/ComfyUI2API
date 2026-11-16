from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from media_gateway.comfy import ComfyUIClient


def settings(**overrides):
    values = {
        "comfyui_base_url": "http://mock-comfy",
        "comfyui_bearer_token": "",
        "comfyui_timeout_seconds": 5.0,
        "task_timeout_seconds": 2.0,
        "poll_seconds": 0.001,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class _FakeSocket:
    def __init__(self, messages):
        self._messages = iter(messages)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._messages)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class _FakeConnection:
    def __init__(self, messages):
        self.socket = _FakeSocket(messages)

    async def __aenter__(self):
        return self.socket

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class _FakeWebsockets:
    def __init__(self, messages):
        self.messages = messages
        self.calls = []

    def connect(self, uri, **kwargs):
        self.calls.append((uri, kwargs))
        return _FakeConnection(self.messages)


def test_websocket_progress_filters_prompt_and_scales_to_percent():
    async def run():
        prompt_id = "prompt-current"
        fake = _FakeWebsockets(
            [
                json.dumps({"type": "progress", "data": {"prompt_id": "other", "value": 100, "max": 100}}),
                json.dumps({"type": "progress", "data": {"prompt_id": prompt_id, "value": 2, "max": 4}}),
                json.dumps({"type": "progress", "data": {"prompt_id": prompt_id, "value": 4, "max": 4}}),
                b"preview-bytes",
            ]
        )
        client = ComfyUIClient(
            settings(),
            base_url="https://192.0.2.10:8188",
            bearer_token="secret",
            auth_mode="basic",
            auth_username="alice",
            tls_verify=False,
        )
        values = []

        async def record(value):
            values.append(value)

        with patch.dict(sys.modules, {"websockets": fake}):
            await client._watch_progress(prompt_id, record, client_id="client-1")
        assert values == [50, 99]
        uri, kwargs = fake.calls[0]
        assert uri == "wss://192.0.2.10:8188/ws?clientId=client-1"
        assert kwargs["proxy"] is None
        assert kwargs["additional_headers"]["Authorization"].startswith("Basic ")
        assert kwargs["ssl"].verify_mode.name == "CERT_NONE"

    asyncio.run(run())


def test_history_polling_still_completes_when_websocket_is_unavailable():
    async def run():
        prompt_id = "prompt-history"

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == f"/history/{prompt_id}":
                return httpx.Response(
                    200,
                    json={
                        prompt_id: {
                            "status": {"status_str": "success", "completed": True},
                            "outputs": {"7": {"videos": [{"filename": "result.mp4", "type": "output"}]}},
                        }
                    },
                    request=request,
                )
            if request.url.path == "/view":
                return httpx.Response(200, content=b"video", headers={"content-type": "video/mp4"}, request=request)
            return httpx.Response(404, request=request)

        client = ComfyUIClient(settings(), transport=httpx.MockTransport(handler))
        await client.start()
        values = []

        async def record(value):
            values.append(value)

        class FailingWebsockets:
            def connect(self, *_args, **_kwargs):
                raise OSError("websocket unavailable")

        try:
            with patch.dict(sys.modules, {"websockets": FailingWebsockets()}):
                outputs = await client.wait_for_video(prompt_id, progress_callback=record)
        finally:
            await client.close()
        assert [item.data for item in outputs] == [b"video"]
        assert values == [1, 99]

    asyncio.run(run())


def test_submitted_prompts_get_distinct_websocket_client_ids():
    async def run():
        seen = []

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/prompt":
                payload = json.loads(request.content)
                seen.append(payload["client_id"])
                return httpx.Response(200, json={"prompt_id": payload["prompt_id"]}, request=request)
            return httpx.Response(404, request=request)

        client = ComfyUIClient(settings(), transport=httpx.MockTransport(handler))
        await client.start()
        try:
            await client.submit({}, "p1")
            await client.submit({}, "p2")
        finally:
            await client.close()
        assert len(seen) == 2
        assert seen[0] != seen[1]
        assert all(item.startswith("comfyui2api-") for item in seen)

    asyncio.run(run())

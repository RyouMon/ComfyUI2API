from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from comfyui2api.clients.comfyui import ComfyUIClient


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


def test_should_report_scaled_progress_when_event_matches_selected_prompt():
    async def run():
        prompt_id = "prompt-current"
        fake = _FakeWebsockets(
            [
                json.dumps(
                    {
                        "type": "progress",
                        "data": {"prompt_id": "other", "value": 100, "max": 100},
                    }
                ),
                json.dumps(
                    {
                        "type": "progress",
                        "data": {"prompt_id": prompt_id, "value": 2, "max": 4},
                    }
                ),
                json.dumps(
                    {
                        "type": "progress",
                        "data": {"prompt_id": prompt_id, "value": 4, "max": 4},
                    }
                ),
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


def test_should_complete_through_history_when_websocket_is_unavailable():
    async def run():
        prompt_id = "prompt-history"

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == f"/history/{prompt_id}":
                return httpx.Response(
                    200,
                    json={
                        prompt_id: {
                            "status": {"status_str": "success", "completed": True},
                            "outputs": {
                                "7": {
                                    "videos": [
                                        {"filename": "result.mp4", "type": "output"}
                                    ]
                                }
                            },
                        }
                    },
                    request=request,
                )
            if request.url.path == "/view":
                return httpx.Response(
                    200,
                    content=b"video",
                    headers={"content-type": "video/mp4"},
                    request=request,
                )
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
                outputs = await client.wait_for_video(
                    prompt_id, progress_callback=record
                )
        finally:
            await client.close()
        assert [item.data for item in outputs] == [b"video"]
        assert values == []

    asyncio.run(run())


def test_should_allocate_distinct_client_ids_when_submitting_multiple_prompts():
    async def run():
        seen = []

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/prompt":
                payload = json.loads(request.content)
                seen.append(payload["client_id"])
                return httpx.Response(
                    200, json={"prompt_id": payload["prompt_id"]}, request=request
                )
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


from uuid import UUID

import pytest

from comfyui2api.workflows.builder import build_graph
from tests.support.settings import TEMPLATE
from tests.support.ui_workflow import (
    _assert_workflow,
    _fixture,
    _sample_object_info,
    _settings,
)


@pytest.mark.parametrize("supplied", [None, {}, {"id": "original", "nodes": []}])
def test_should_embed_provided_or_generated_workflow_when_submitting_pipeline(supplied):
    case = _fixture("sockets.json")
    sent = []
    lookups = []

    async def handler(request: httpx.Request):
        if request.url.path == "/prompt":
            sent.append(json.loads(request.content))
            return httpx.Response(200, json={"prompt_id": "fixed-prompt"})
        name = request.url.path.removeprefix("/object_info/")
        lookups.append(name)
        if name not in case["object_info"]:
            return httpx.Response(404)
        return httpx.Response(200, json={name: case["object_info"][name]})

    async def run():
        client = ComfyUIClient(_settings(), transport=httpx.MockTransport(handler))
        await client.start()
        try:
            return await client.submit(
                case["graph"], "fixed-prompt", ui_workflow=supplied
            )
        finally:
            await client.close()

    assert asyncio.run(run()) == "fixed-prompt"
    (payload,) = sent
    assert payload["prompt"] == case["graph"]
    assert payload["prompt_id"] == "fixed-prompt"
    workflow = payload["extra_data"]["extra_pnginfo"]["workflow"]
    if supplied is not None:
        assert not lookups
        assert workflow == supplied
    else:
        assert sorted(lookups) == ["ExternalSource", "FrameMix", "ImageSource"]
        assert UUID(workflow["id"]).version == 4
        _assert_workflow(workflow, {**case["expected"], "id": workflow["id"]})


def test_should_cache_object_info_when_submitting_metadata_repeatedly():
    async def run():
        object_info = _sample_object_info()
        object_info_calls: list[str] = []
        submitted_payloads: list[dict] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/object_info/"):
                ct = request.url.path.removeprefix("/object_info/")
                object_info_calls.append(ct)
                if ct in object_info:
                    return httpx.Response(
                        200, json={ct: object_info[ct]}, request=request
                    )
                return httpx.Response(404, request=request)
            if request.url.path == "/prompt":
                body = json.loads(request.content)
                submitted_payloads.append(body)
                return httpx.Response(
                    200, json={"prompt_id": body["prompt_id"]}, request=request
                )
            return httpx.Response(404, request=request)

        graph = {
            "60": {"class_type": "RandomNoise", "inputs": {"noise_seed": 42}},
            "7": {
                "class_type": "SaveVideo",
                "inputs": {
                    "video": ["60", 0],
                    "filename_prefix": "media-gateway/test",
                    "format": "mp4",
                    "format.codec": "h264",
                    "format.codec.encoding": "auto",
                    "codec": "auto",
                },
            },
        }
        client = ComfyUIClient(_settings(), transport=httpx.MockTransport(handler))
        await client.start()
        try:
            await client.submit(graph, "p1")
            await client.submit(graph, "p2")
        finally:
            await client.close()

        assert len(submitted_payloads) == 2
        # object_info fetched once per class_type and reused from cache on second submit
        assert sorted(object_info_calls) == ["RandomNoise", "SaveVideo"]

        for payload in submitted_payloads:
            wf = payload["extra_data"]["extra_pnginfo"]["workflow"]
            assert wf["version"] == 0.4
            assert wf["last_link_id"] == 1
            assert len(wf["nodes"]) == 2
            save_node = next(n for n in wf["nodes"] if n["type"] == "SaveVideo")
            assert save_node["widgets_values"] == [
                "media-gateway/test",
                "mp4",
                "h264",
                "auto",
                "auto",
            ]

    asyncio.run(run())


def test_should_attach_workflow_when_object_info_returns_404():
    async def run():
        submitted_payloads: list[dict] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/prompt":
                body = json.loads(request.content)
                submitted_payloads.append(body)
                return httpx.Response(
                    200, json={"prompt_id": body["prompt_id"]}, request=request
                )
            return httpx.Response(404, request=request)

        graph, _ = build_graph(
            TEMPLATE,
            request={
                "prompt": "sunrise over ocean",
                "seconds": 1,
                "seed": 777,
                "mode": "image",
            },
            uploaded_media={"images": [], "videos": [], "audios": []},
            task_id="tsk_offline_wf",
        )
        client = ComfyUIClient(_settings(), transport=httpx.MockTransport(handler))
        await client.start()
        try:
            await client.submit(graph, "p-offline")
        finally:
            await client.close()

        assert len(submitted_payloads) == 1
        wf = submitted_payloads[0]["extra_data"]["extra_pnginfo"]["workflow"]
        assert wf["version"] == 0.4
        assert len(wf["nodes"]) == len(graph)
        assert wf["last_link_id"] == len(wf["links"])
        prompt_node = next(n for n in wf["nodes"] if n["id"] == 8)
        assert prompt_node["widgets_values_named"]["value"] == "sunrise over ocean"

    asyncio.run(run())


@pytest.mark.parametrize(("name", "code"), [("failed","COMFYUI_JOB_FAILED"),("done","COMFYUI_NO_OUTPUT")])
def test_should_reject_missing_output_when_history_is_terminal(name,code):
    from comfyui2api.clients.comfyui import ComfyUIError

    record = {"status":{"completed":True, "status_str":name}, "outputs":{}}
    with pytest.raises(ComfyUIError) as caught:
        ComfyUIClient.history_files(record, "7", "video")
    assert caught.value.code == code

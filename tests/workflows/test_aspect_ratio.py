from __future__ import annotations

import httpx
import pytest

from tests.support.assertions import wait_task
from tests.support.factories import png_data_url
from tests.support.generation import exif_rotated_jpeg_data_url


def test_should_respect_orientation_when_inferring_ratio_from_image(env):
    client, backend, _, _ = env
    # 1. Portrait 600x900 (2:3) image edit at 1MP -> 832x1248
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "change dress color to red",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [{"url": png_data_url(600, 900), "name": "portrait.png"}],
        },
        headers={"Idempotency-Key": "auto-img-portrait"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    assert task["outputs"][0]["width"] == 832
    assert task["outputs"][0]["height"] == 1248
    detail = client.get(f"/v1/tasks/{task['id']}/details").json()
    assert detail["normalized_request"]["ratio"] == "2:3"
    assert detail["normalized_request"]["width"] == 832
    assert detail["normalized_request"]["height"] == 1248

    # 2. Non-standard 1200x1500 (4:5) image edit preserves 4:5 closely
    res2 = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "add sunglasses",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [{"url": png_data_url(1200, 1500), "name": "four-five.png"}],
        },
        headers={"Idempotency-Key": "auto-img-4-5"},
    )
    assert res2.status_code == 202, res2.text
    task2 = wait_task(client, res2.json()["id"])
    assert task2["status"] == "completed", task2
    w2, h2 = task2["outputs"][0]["width"], task2["outputs"][0]["height"]
    assert abs((w2 / h2) - 0.8) < 0.02

    # 3. EXIF orientation=6 swaps raw 900x600 into display 600x900 (portrait)
    res3 = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "brighten lighting",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [
                {
                    "url": exif_rotated_jpeg_data_url(900, 600, orientation=6),
                    "name": "phone.jpg",
                }
            ],
        },
        headers={"Idempotency-Key": "auto-img-exif"},
    )
    assert res3.status_code == 202, res3.text
    task3 = wait_task(client, res3.json()["id"])
    assert task3["status"] == "completed", task3
    assert task3["outputs"][0]["width"] < task3["outputs"][0]["height"]
    assert (task3["outputs"][0]["width"], task3["outputs"][0]["height"]) == (832, 1248)


def test_should_prefer_ir_or_default_when_request_has_only_text(env):
    client, _, llm, _ = env
    llm.ir_ratio = "9:16"
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": True,
            "prompt": "vertical phone wallpaper of starry mountains",
            "ratio": "auto",
            "resolution": "1MP",
        },
        headers={"Idempotency-Key": "auto-t2i-ir"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    assert task["outputs"][0]["width"] < task["outputs"][0]["height"]
    detail = client.get(f"/v1/tasks/{task['id']}/details").json()
    assert detail["normalized_request"]["ratio"] == "9:16"

    # Direct text-only auto ratio falls back to model default concrete ratio (1:1)
    res2 = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "minimal logo",
            "ratio": "auto",
            "resolution": "1MP",
        },
        headers={"Idempotency-Key": "auto-t2i-direct"},
    )
    assert res2.status_code == 202, res2.text
    task2 = wait_task(client, res2.json()["id"])
    assert task2["status"] == "completed", task2
    assert task2["outputs"][0]["width"] == task2["outputs"][0]["height"] == 1024


def test_should_use_valid_h3_dimensions_when_video_uses_a_reference_image(env):
    client, backend, _, _ = env
    # Portrait 720x1280 (9:16) first frame -> standard H3 9:16
    res = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimaxh3",
            "context_ir": False,
            "ratio": "auto",
            "resolution": "480P",
            "duration": 1,
            "content": [
                {"type": "text", "text": "gentle wind blows through hair"},
                {
                    "type": "image_url",
                    "image_url": {"url": png_data_url(720, 1280), "name": "first.png"},
                    "role": "first_frame",
                },
            ],
        },
        headers={"Idempotency-Key": "auto-vid-9-16"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    graph = list(backend.jobs.values())[-1]
    assert graph["3"]["inputs"]["aspect_ratio"] == "9:16"
    assert graph["3"]["inputs"]["resolution"] == "480P"
    assert graph["3"]["inputs"]["width"] < graph["3"]["inputs"]["height"]

    # Non-preset 1200x1500 (4:5) first frame -> H3 gets resolution="custom" + exact aligned 4:5 + valid combo aspect_ratio
    res2 = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimaxh3",
            "context_ir": False,
            "ratio": "auto",
            "resolution": "480P",
            "duration": 1,
            "content": [
                {"type": "text", "text": "camera slowly pushes in"},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": png_data_url(1200, 1500),
                        "name": "photo45.png",
                    },
                    "role": "first_frame",
                },
            ],
        },
        headers={"Idempotency-Key": "auto-vid-4-5"},
    )
    assert res2.status_code == 202, res2.text
    task2 = wait_task(client, res2.json()["id"])
    assert task2["status"] == "completed", task2
    graph2 = list(backend.jobs.values())[-1]
    assert graph2["3"]["inputs"]["resolution"] == "custom"
    assert graph2["3"]["inputs"]["aspect_ratio"] in {
        "1:1",
        "2:3",
        "3:2",
        "3:4",
        "4:3",
        "9:16",
        "16:9",
        "21:9",
    }
    assert (
        abs((graph2["3"]["inputs"]["width"] / graph2["3"]["inputs"]["height"]) - 0.8)
        < 0.04
    )


def test_should_report_node_errors_when_normalizing_custom_graph_without_node_eight(
    env, tmp_path
):

    import httpx

    from comfyui2api.clients.comfyui import ComfyUIClient, ComfyUIError
    from comfyui2api.workflows.builder import ASPECT_RATIOS

    client, backend, _, app = env
    # Subgraph-exported MiniMaxH3Easy workflow (like minimaxh3-dasiwa-context-ir) binds prompt directly on Node 3 without Node 8
    dasiwa_graph = {
        "2": {
            "class_type": "MiniMaxH3EasyMediaLoader",
            "inputs": {"media_state": "{}"},
        },
        "3": {
            "class_type": "MiniMaxH3Easy",
            "inputs": {
                "mode": "image",
                "prompt": "",
                "resolution": "720P",
                "aspect_ratio": "16:9",
                "width": 1280,
                "height": 720,
                "seconds": 5,
                "keyframe_role": "first",
                "ref_image_size": "match",
            },
        },
        "7": {
            "class_type": "SaveVideo",
            "inputs": {"filename_prefix": "media-gateway/test"},
        },
    }
    bindings = [
        {
            "key": "media_state",
            "label": "media_state",
            "node_id": "2",
            "field": "media_state",
        },
        {"key": "mode", "label": "mode", "node_id": "3", "field": "mode"},
        {
            "key": "resolution",
            "label": "resolution",
            "node_id": "3",
            "field": "resolution",
        },
        {"key": "ratio", "label": "ratio", "node_id": "3", "field": "aspect_ratio"},
        {"key": "width", "label": "width", "node_id": "3", "field": "width"},
        {"key": "height", "label": "height", "node_id": "3", "field": "height"},
        {"key": "seconds", "label": "seconds", "node_id": "3", "field": "seconds"},
        {
            "key": "keyframe_role",
            "label": "keyframe_role",
            "node_id": "3",
            "field": "keyframe_role",
        },
        {
            "key": "ref_image_size",
            "label": "ref_image_size",
            "node_id": "3",
            "field": "ref_image_size",
        },
        {
            "key": "filename_prefix",
            "label": "filename_prefix",
            "node_id": "7",
            "field": "filename_prefix",
        },
        {"key": "prompt", "label": "prompt", "node_id": "3", "field": "prompt"},
    ]
    app.state.admin.upsert(
        "video_models",
        {
            "id": "dasiwa-custom-h3",
            "name": "Dasiwa Custom H3",
            "enabled": True,
            "context_ir_enabled": False,
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "api_json": dasiwa_graph,
                    "input_bindings": bindings,
                    "comfyui_url": "http://mock-comfy",
                    "output_node_id": "7",
                    "enabled": True,
                }
            ],
        },
    )

    # 832x1152 (13:18) reference photo with ratio="auto", resolution="720P"
    res = client.post(
        "/v1/videos/generations",
        json={
            "model": "dasiwa-custom-h3",
            "context_ir": False,
            "ratio": "auto",
            "resolution": "720P",
            "duration": 5,
            "content": [
                {"type": "text", "text": "2D anime scene"},
                {
                    "type": "image_url",
                    "image_url": {"url": png_data_url(832, 1152), "name": "13x18.png"},
                    "role": "first_frame",
                },
            ],
        },
        headers={"Idempotency-Key": "dasiwa-auto-13-18"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    submitted = list(backend.jobs.values())[-1]
    assert submitted["3"]["inputs"]["resolution"] == "custom"
    assert submitted["3"]["inputs"]["aspect_ratio"] in ASPECT_RATIOS
    assert submitted["3"]["inputs"]["width"] == 832
    assert submitted["3"]["inputs"]["height"] == 1152

    # Verify ComfyUI HTTP 400 node_errors details are surfaced in error message
    async def _reject_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "type": "prompt_outputs_failed_validation",
                    "message": "Prompt outputs failed validation",
                },
                "node_errors": {
                    "3": {
                        "class_type": "MiniMaxH3Easy",
                        "errors": [
                            {
                                "message": "Value not in list",
                                "details": "aspect_ratio: '13:18' not in ['1:1', '16:9']",
                            }
                        ],
                    }
                },
            },
            request=request,
        )

    async def _check_error() -> None:
        c = ComfyUIClient(
            app.state.settings,
            transport=httpx.MockTransport(_reject_handler),
            base_url="http://mock-comfy",
        )
        await c.start()
        try:
            with pytest.raises(ComfyUIError) as exc_info:
                await c.submit(
                    {"3": {"class_type": "MiniMaxH3Easy", "inputs": {}}}, "pid-test"
                )
            assert "节点 3 (MiniMaxH3Easy)" in str(exc_info.value)
            assert "aspect_ratio: '13:18'" in str(exc_info.value)
        finally:
            await c.close()

    client.portal.call(_check_error)

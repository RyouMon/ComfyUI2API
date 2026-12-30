from __future__ import annotations

import base64
import time

import pytest

from comfyui2api.generation.manager import task_payload
from tests.support.factories import PNG_BYTES


def test_should_hide_from_both_routes_when_video_is_deleted(gateway):
    client, _ = gateway
    body = {
        "model": "minimaxh3",
        "content": [
            {"type": "text", "text": "video visibility"},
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
    }
    headers = {"Idempotency-Key": "legacy-visibility"}
    create = "/v1/videos/generations"
    accepted = client.post(create, json=body, headers=headers)
    assert accepted.status_code == 202, accepted.text
    task_id = accepted.json()["id"]
    task = f"/v1/tasks/{task_id}"
    legacy = f"/v1/videos/{task_id}"
    deadline = time.monotonic() + 10
    while True:
        result = client.get(task).json()
        if result["status"] in {"completed", "failed"} or time.monotonic() > deadline:
            break
        time.sleep(0.05)
    assert result["status"] == "completed", result
    assert client.get(legacy).json()["video_url"] == legacy + "/content"
    assert client.get(legacy + "/content").content == b"MOCK-MP4"
    assert (
        client.get(legacy + "/content", headers={"Range": "bytes=0-3"}).content
        == b"MOCK"
    )
    assert client.delete(task).status_code == 204

    for path in (task, result["outputs"][0]["url"], legacy, legacy + "/content"):
        assert client.get(path).status_code == 404, path
    assert client.post(legacy + "/cancel").status_code == 404
    assert client.post(create, json=body, headers=headers).status_code == 410


@pytest.mark.parametrize(
    "method,suffix", [("GET", ""), ("GET", "/content"), ("POST", "/cancel")]
)
def test_should_reject_video_operations_when_task_is_an_image(gateway, method, suffix):
    client, store = gateway
    store.create("img", {"media_type": "image", "model": "test", "prompt": "test"})
    path = "/v1/videos/img" + suffix
    assert (
        client.request(method, path, headers={"Authorization": ""}).status_code == 401
    )
    response = client.request(method, path)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "HTTP_404"
    assert store.get("img")["status"] == "queued"


def test_should_preserve_legacy_errors_when_cancelling_active_video(gateway):
    client, store = gateway
    row = store.create(
        "vid", {"media_type": "video", "model": "test", "prompt": "test"}
    )
    path = "/v1/videos/vid"
    assert client.get(path).json() == task_payload(row)
    assert client.get(path + "/content").status_code == 409
    assert client.post(path + "/cancel").json()["status"] == "cancelled"
    assert client.get("/v1/tasks/vid").json()["status"] == "cancelled"
    assert client.get("/v1/tasks/unknown").json()["error"]["code"] == "TASK_NOT_FOUND"

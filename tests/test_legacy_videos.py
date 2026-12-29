"""Exercise the three deployed, undocumented video endpoints through HTTP."""
import base64
import time
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from media_gateway.main import create_app
from media_gateway.tasks import task_payload
from test_gateway import MockComfy, PNG_BYTES, make_settings


@pytest.fixture
def gateway(tmp_path):
    settings = replace(make_settings(tmp_path), gateway_token="test-only")
    app = create_app(settings, comfy_transport=httpx.MockTransport(MockComfy()))
    with TestClient(app, headers={"Authorization": "Bearer test-only"}) as client:
        yield client, app.state.manager.store


def test_deleted_video_is_invisible_through_both_apis(gateway):
    client, _ = gateway
    body = {
        "model": "minimaxh3",
        "content": [
            {"type": "text", "text": "video visibility"},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()},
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
    assert client.get(legacy + "/content", headers={"Range": "bytes=0-3"}).content == b"MOCK"
    assert client.delete(task).status_code == 204

    for path in (task, result["outputs"][0]["url"], legacy, legacy + "/content"):
        assert client.get(path).status_code == 404, path
    assert client.post(legacy + "/cancel").status_code == 404
    assert client.post(create, json=body, headers=headers).status_code == 410


@pytest.mark.parametrize("method,suffix", [("GET", ""), ("GET", "/content"), ("POST", "/cancel")])
def test_video_endpoints_never_act_on_images(gateway, method, suffix):
    client, store = gateway
    store.create("img", {"media_type": "image", "model": "test", "prompt": "test"})
    path = "/v1/videos/img" + suffix
    assert client.request(method, path, headers={"Authorization": ""}).status_code == 401
    response = client.request(method, path)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "HTTP_404"
    assert store.get("img")["status"] == "queued"


def test_active_video_supports_legacy_cancel_and_keeps_original_errors(gateway):
    client, store = gateway
    row = store.create("vid", {"media_type": "video", "model": "test", "prompt": "test"})
    path = "/v1/videos/vid"
    assert client.get(path).json() == task_payload(row)
    assert client.get(path + "/content").status_code == 409
    assert client.post(path + "/cancel").json()["status"] == "cancelled"
    assert client.get("/v1/tasks/vid").json()["status"] == "cancelled"
    assert client.get("/v1/tasks/unknown").json()["error"]["code"] == "TASK_NOT_FOUND"


def test_only_production_operations_are_published(gateway):
    client, _ = gateway
    paths = client.get("/openapi.json").json()["paths"]
    tasks = "/v1/tasks/{task_id}"
    expected = {
        "/v1/images/generations": {"post"},
        "/v1/videos/generations": {"post"},
        "/v1/models": {"get"},
        "/v1/models/{model_id}": {"get"},
        "/v1/tasks": {"get"},
        tasks: {"get", "delete"},
        tasks + "/cancel": {"post"},
        tasks + "/retry": {"post"},
        tasks + "/details": {"get"},
        tasks + "/inputs/{input_id}": {"get"},
        tasks + "/outputs/{output_id}": {"get"},
    }
    assert {p: set(ops) for p, ops in paths.items() if p.startswith("/v1/")} == expected
    assert client.post("/v1/videos", json={}).status_code == 404
    for prefix in ("/v1/videos/", "/v1/tasks/"):
        assert client.get(prefix + "missing/events").status_code == 404

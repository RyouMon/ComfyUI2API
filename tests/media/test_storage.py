from __future__ import annotations

import base64
import json

from comfyui2api.media.storage import externalize_inline_media, task_input_path
from tests.support.factories import PNG_BYTES
from tests.support.settings import make_settings


def test_should_write_inline_media_when_externalizing_task_request(tmp_path):
    settings = make_settings(tmp_path)
    data_url = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
    request = {
        "model": "image-model",
        "images": [{"type": "base64", "data": data_url, "name": "参考图.png"}],
        "original_request": {
            "content": [{"type": "image_url", "image_url": {"url": data_url}}]
        },
    }

    transformed = externalize_inline_media(request, settings, "tsk_media")
    serialized = json.dumps(transformed, ensure_ascii=False)

    assert "base64" not in serialized
    assert transformed["images"][0]["path"] == "inputs/image-01.png"
    assert (
        transformed["original_request"]["content"][0]["image_url"]["path"]
        == "inputs/image-01.png"
    )
    path = task_input_path(settings.task_dir("tsk_media"), transformed["images"][0])
    assert path.read_bytes() == PNG_BYTES


from tests.support.assertions import wait
from tests.support.factories import body


def test_should_avoid_loopback_download_when_using_gateway_output(service):
    client, backend, app = service
    profile = app.state.admin.get_with_secrets("video_models", "test-image")
    profile["config_json"]["generation"].update(
        modes=["text", "reference"], max_images=1
    )
    app.state.admin.upsert("video_models", profile, "test-image")
    first = client.post(
        "/v1/images/generations",
        json=body(),
        headers={"Idempotency-Key": "reuse-source"},
    ).json()["id"]
    output = wait(client, first)["outputs"][0]
    response = client.post(
        "/v1/images/generations",
        json=body(images=[{"url": "http://testserver" + output["url"]}]),
        headers={"Idempotency-Key": "reuse-target"},
    )
    assert response.status_code == 202, response.text
    task = wait(client, response.json()["id"])
    assert task["status"] == "completed", task
    detail = client.get("/v1/tasks/" + task["id"] + "/details").json()
    assert (
        client.get(detail["inputs"][0]["url"]).content
        == client.get(output["url"]).content
    )

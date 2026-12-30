from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from tests.support.assertions import wait
from tests.support.factories import body


def test_should_return_exact_batch_when_replaying_then_deleting_request(service):
    client, backend, app = service
    request = body(n=2, output_format="webp", metadata={"session_id": "session-a"})
    accepted = client.post(
        "/v1/images/generations", json=request, headers={"Idempotency-Key": "one"}
    )
    assert accepted.status_code == 202, accepted.text
    tid = accepted.json()["id"]
    task = wait(client, tid)
    assert task["status"] == "completed", task
    assert len(task["outputs"]) == 2
    assert len(backend.jobs) == 2
    assert task["version"] > accepted.json()["version"]
    for output in task["outputs"]:
        result = client.get(output["url"])
        assert result.headers["content-type"] == "image/webp"
        assert Image.open(io.BytesIO(result.content)).size == (64, 64)
    replay = client.post(
        "/v1/images/generations", json=request, headers={"Idempotency-Key": "one"}
    )
    assert replay.status_code == 200 and replay.json()["id"] == tid
    assert (
        client.post(
            "/v1/images/generations",
            json=body(prompt="changed"),
            headers={"Idempotency-Key": "one"},
        ).status_code
        == 409
    )
    detail = client.get("/v1/tasks/" + tid + "/details")
    assert detail.status_code == 200, detail.text
    assert {
        k: v for k, v in detail.json()["original_request"].items() if v is not None
    } == request | {"images": [], "parameters": {}}
    assert len(client.get("/v1/tasks?session_id=session-a").json()["data"]) == 1
    assert len(client.get("/v1/tasks?session_id=session-b").json()["data"]) == 0
    assert client.delete("/v1/tasks/" + tid).status_code == 204
    assert client.get("/v1/tasks/" + tid).status_code == 404
    assert (
        client.post(
            "/v1/images/generations", json=request, headers={"Idempotency-Key": "one"}
        ).status_code
        == 410
    )


def test_should_persist_failure_when_input_preparation_fails(service):
    client, backend, app = service
    profile = app.state.admin.get_with_secrets("video_models", "test-image")
    profile["config_json"]["generation"].update(
        modes=["text", "reference"], max_images=1
    )
    app.state.admin.upsert("video_models", profile, "test-image")
    result = client.post(
        "/v1/images/generations",
        json=body(images=[{"url": "data:image/png;base64,eA=="}]),
        headers={"Idempotency-Key": "bad-media"},
    )
    assert result.status_code == 202, result.text
    # Decoding and media validation must fail after durable acceptance, before submission.
    task = wait(client, result.json()["id"])
    assert task["status"] == "failed", task
    assert client.get("/v1/tasks").json()["data"][0]["id"] == task["id"]


@pytest.mark.parametrize("fmt", ["png", "webp"])
def test_should_retain_submitted_prompt_when_downloading_each_image(service, fmt):
    client, backend, _ = service
    accepted = client.post(
        "/v1/images/generations",
        json=body(seed=41, n=2, output_format=fmt),
        headers={"Idempotency-Key": "metadata-" + fmt},
    )
    assert accepted.status_code == 202, accepted.text
    task = wait(client, accepted.json()["id"])
    assert task["status"] == "completed", task
    assert len(task["outputs"]) == len(backend.jobs) == 2
    for index, (asset, (pid, graph)) in enumerate(
        zip(task["outputs"], backend.jobs.items())
    ):
        raw = client.get(asset["url"], params={"download": "true"}).content
        assert len(raw) == asset["size_bytes"]
        with Image.open(io.BytesIO(raw)) as image:
            if fmt == "png":
                assert raw == backend.png_outputs[pid]
                prompt = json.loads(image.info["prompt"])
            else:
                label, text = image.getexif()[0x0110].split(":", 1)
                assert label == "prompt"
                prompt = json.loads(text)
        assert prompt == graph
        assert prompt["1"]["inputs"]["seed"] == asset["seed"] == 41 + index

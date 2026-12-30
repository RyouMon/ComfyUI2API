from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import replace

import httpx

from comfyui2api.workflows.normalization import _workflow_items
from tests.support.assertions import wait
from tests.support.comfyui_instances import create
from tests.support.factories import body


def test_should_protect_secrets_and_references_when_editing_instances(service):
    client, _, app = service
    item = create(client)
    assert item["base_url"] == "http://workstation:8188"
    assert item["comfyui_token_configured"] and "comfyui_token" not in item
    assert "test-secret" not in client.get("/admin/bootstrap").text
    assert client.get("/admin/comfyui-instances/test-instance").json()["models"] == []
    assert (
        client.post("/admin/comfyui-instances", json={"id": item["id"]}).status_code
        == 409
    )
    assert (
        client.patch("/admin/comfyui-instances/missing", json={"name": "x"}).status_code
        == 404
    )
    assert client.get("/admin/comfyui-instances/missing").status_code == 404
    for url in (
        "file:///tmp/test",
        "http://user:pass@example.com",
        "http://example.com/?token=secret",
        "localhost:8188",
        "http://example.com:xyz",
    ):
        assert (
            client.patch(
                "/admin/comfyui-instances/test-instance", json={"base_url": url}
            ).status_code
            == 422
        )
    assert (
        client.patch(
            "/admin/comfyui-instances/test-instance", json={"name": ""}
        ).status_code
        == 422
    )
    response = client.patch(
        "/admin/comfyui-instances/test-instance",
        json={"name": "工作站改名", "comfyui_token": ""},
    )
    assert response.status_code == 200 and response.json()["comfyui_token_configured"]
    assert (
        app.state.admin.get_with_secrets("comfyui_instances", item["id"])[
            "comfyui_token"
        ]
        == "test-secret"
    )
    client.patch("/admin/comfyui-instances/test-instance", json={"clear_token": True})
    assert (
        app.state.admin.get_with_secrets("comfyui_instances", item["id"])[
            "comfyui_token"
        ]
        == ""
    )
    old = app.state.admin.get("video_models", "test-image")["comfyui_instance_id"]
    bound = client.patch(
        "/admin/video-models/test-image", json={"comfyui_instance_id": item["id"]}
    )
    assert bound.status_code == 200, bound.text
    assert bound.json()["workflows"][0]["comfyui_instance_id"] is None
    assert (
        client.get("/admin/comfyui-instances/test-instance").json()["models"][0]["id"]
        == "test-image"
    )
    assert client.delete("/admin/comfyui-instances/test-instance").status_code == 409
    client.patch("/admin/video-models/test-image", json={"comfyui_instance_id": old})
    assert (
        client.delete("/admin/comfyui-instances/test-instance").json()["deleted"]
        is True
    )


def test_should_block_new_jobs_only_when_disabling_an_instance(service, monkeypatch):
    client, backend, app = service
    create(client)
    client.patch(
        "/admin/video-models/test-image", json={"comfyui_instance_id": "test-instance"}
    )
    seen = []

    async def transport(request):
        seen.append(
            (request.url.host, request.headers.get("authorization"), request.url.path)
        )
        return await backend(request)

    app.state.manager.comfy._transport = httpx.MockTransport(transport)
    gate = threading.Event()
    process = app.state.manager._process

    async def delayed(task_id):
        while not gate.is_set():
            await asyncio.sleep(0.01)
        await process(task_id)

    monkeypatch.setattr(app.state.manager, "_process", delayed)
    try:
        response = client.post(
            "/v1/images/generations",
            json=body(),
            headers={"Idempotency-Key": "instance-pin"},
        )
        assert response.status_code == 202, response.text
        task_id = response.json()["id"]
        stored = app.state.manager.get(task_id)["request"]
        assert stored["comfyui_instance_id"] == "test-instance"
        assert (
            stored["comfyui_url"] == "http://workstation:8188"
            and stored["comfyui_token"] == "test-secret"
        )
        client.patch(
            "/admin/comfyui-instances/test-instance",
            json={
                "base_url": "http://moved:8188",
                "comfyui_token": "changed-secret",
                "enabled": False,
            },
        )
        rejected = client.post(
            "/v1/images/generations",
            json=body(),
            headers={"Idempotency-Key": "disabled-instance"},
        )
        assert rejected.status_code == 422 and "已停用" in rejected.text
    finally:
        gate.set()
    assert wait(client, task_id)["status"] == "completed"
    assert seen and all(
        host == "workstation" and auth == "Bearer test-secret" for host, auth, _ in seen
    )


def test_should_use_no_credentials_when_instance_token_is_blank(service):
    client, _, app = service
    item = create(client, comfyui_token="")
    client.patch(
        "/admin/video-models/test-image", json={"comfyui_instance_id": item["id"]}
    )
    settings = replace(app.state.settings, comfyui_bearer_token="environment-secret")
    profile = app.state.admin.get_with_secrets("video_models", "test-image")
    assert _workflow_items(profile, settings)[0]["comfyui_token"] == ""


def test_should_cancel_on_original_connection_when_instance_was_edited(service):
    client, backend, app = service
    create(client)
    client.patch(
        "/admin/video-models/test-image", json={"comfyui_instance_id": "test-instance"}
    )
    seen = []
    backend.block = True

    async def transport(request):
        seen.append(
            (request.url.host, request.headers.get("authorization"), request.url.path)
        )
        return await backend(request)

    app.state.manager.comfy._transport = httpx.MockTransport(transport)
    task_id = client.post(
        "/v1/images/generations",
        json=body(),
        headers={"Idempotency-Key": "instance-cancel"},
    ).json()["id"]
    for _ in range(100):
        if app.state.manager.get(task_id).get("comfy_prompt_id"):
            break
        time.sleep(0.02)
    assert app.state.manager.get(task_id).get("comfy_prompt_id")
    client.patch(
        "/admin/comfyui-instances/test-instance",
        json={"base_url": "http://moved:8188", "comfyui_token": "new-key"},
    )
    assert client.post("/v1/tasks/" + task_id + "/cancel").status_code == 200
    assert wait(client, task_id)["status"] == "cancelled"
    cancellation = [entry for entry in seen if entry[2].endswith("/cancel")]
    assert cancellation and all(
        host == "workstation" and auth == "Bearer test-secret"
        for host, auth, _ in cancellation
    )


import pytest

from tests.support.instance_tls import GPU, ROUTE, TABLE


@pytest.mark.parametrize(
    ("method", "invalid"), [("POST", "false"), ("PATCH", "false"), ("PUT", 0)]
)
def test_should_preserve_secrets_when_tls_field_is_invalid(service, method, invalid):
    client, _, app = service
    admin = app.state.admin
    path = ROUTE
    if method != "POST":
        admin.upsert(TABLE, {**GPU, "tls_verify": False})
        path += "/gpu"
    before = admin.get_raw(TABLE, "gpu")
    result = client.request(
        method,
        path,
        json={
            **GPU,
            "tls_verify": invalid,
            "comfyui_token": "replacement-token",
            "name": "Changed",
        },
    )
    assert result.status_code == 422
    assert result.json()["detail"]["code"] == "CONFIG_INVALID"
    assert (
        "replacement-token" not in result.text
        and GPU["comfyui_token"] not in result.text
    )
    assert admin.get_raw(TABLE, "gpu") == before

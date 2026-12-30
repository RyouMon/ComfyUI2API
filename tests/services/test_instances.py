from __future__ import annotations

import asyncio
import json

import httpx

from comfyui2api.services.instances import check_health
from tests.support.comfyui_instances import create


def test_should_report_queue_or_safe_error_when_checking_health(service):
    client, _, app = service
    instance = create(client)

    def backend(request):
        assert request.headers["authorization"] == "Bearer test-secret"
        if request.url.path == "/system_stats":
            return httpx.Response(
                200,
                json={
                    "system": {
                        "comfyui_version": "test-v1",
                        "argv": ["--secret", "never-expose"],
                    },
                    "devices": [
                        {
                            "name": "Test GPU",
                            "type": "cuda",
                            "vram_total": 24 * 1024**3,
                            "vram_free": 12 * 1024**3,
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "queue_running": [[1, "private-prompt-id"]],
                "queue_pending": [[2], [3]],
            },
        )

    app.state.manager.comfy._transport = httpx.MockTransport(backend)
    result = client.get("/admin/comfyui-instances/test-instance/health")
    assert result.status_code == 200
    assert result.json()["ok"] and result.json()["queue"] == {
        "running": 1,
        "pending": 2,
    }
    assert result.json()["version"] == "test-v1"
    assert (
        "never-expose" not in result.text
        and "private-prompt-id" not in result.text
        and "test-secret" not in result.text
    )
    raw = app.state.admin.get_with_secrets("comfyui_instances", instance["id"])
    auth = asyncio.run(
        check_health(
            app.state.settings,
            httpx.MockTransport(lambda _: httpx.Response(401, text="test-secret")),
            raw,
        )
    )
    assert (
        not auth["ok"]
        and auth["code"] == "COMFYUI_AUTH"
        and "test-secret" not in json.dumps(auth)
    )
    bad = asyncio.run(
        check_health(
            app.state.settings,
            httpx.MockTransport(lambda _: httpx.Response(200, json={})),
            raw,
        )
    )
    assert not bad["ok"] and bad["code"] == "COMFYUI_PROTOCOL"

    def timeout(_):
        raise httpx.ConnectTimeout("private-url-token")

    timed = asyncio.run(
        check_health(app.state.settings, httpx.MockTransport(timeout), raw)
    )
    assert not timed["ok"] and timed["code"] == "COMFYUI_TIMEOUT"
    assert client.get("/admin/comfyui-instances/missing/health").status_code == 404


def test_should_apply_proxy_auth_and_tls_when_checking_custom_connection(service):
    client, _, app = service
    item = create(
        client,
        auth_mode="basic",
        auth_username="comfyui",
        proxy_url="http://host.docker.internal:7890",
        tls_verify=False,
    )
    raw = app.state.admin.get_with_secrets("comfyui_instances", item["id"])
    seen = []

    def backend(request):
        seen.append(request)
        if request.url.path == "/system_stats":
            return httpx.Response(
                200, json={"system": {"comfyui_version": "basic-v1"}, "devices": []}
            )
        return httpx.Response(200, json={"queue_running": [], "queue_pending": []})

    result = asyncio.run(
        check_health(app.state.settings, httpx.MockTransport(backend), raw)
    )
    assert result["ok"] and result["version"] == "basic-v1"
    assert seen and all(
        request.headers.get("authorization", "").startswith("Basic ")
        for request in seen
    )
    assert raw["auth_mode"] == "basic" and raw["auth_username"] == "comfyui"
    assert (
        raw["proxy_url"] == "http://host.docker.internal:7890" and not raw["tls_verify"]
    )

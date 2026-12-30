from __future__ import annotations

from tests.support.assertions import wait
from tests.support.factories import body


def test_should_reuse_http_task_when_mcp_replays_same_key(service):
    client, backend, _ = service
    key = "shared-image-request"
    response = client.post(
        "/v1/images/generations", json=body(), headers={"Idempotency-Key": key}
    )
    assert response.status_code == 202
    task_id = response.json()["id"]
    assert wait(client, task_id)["status"] == "completed"
    reply = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "generate_image",
                "arguments": body(idempotency_key=key, include_preview="none"),
            },
        },
    )
    result = reply.json()["result"]["structuredContent"]
    assert result["idempotency_replayed"] is True
    assert result["task"]["id"] == task_id
    assert len(backend.jobs) == 1


def test_should_skip_ir_when_model_disables_prompting(service, calls_after_disable):
    client, _, _ = service
    response = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "generate_image",
                "arguments": body(include_preview="none", wait=False),
            },
        },
    )
    result = response.json()["result"]
    assert not result["isError"], result
    task = wait(client, result["structuredContent"]["task"]["id"])
    assert task["status"] == "completed"
    assert calls_after_disable == []

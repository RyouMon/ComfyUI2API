from __future__ import annotations

from tests.support.assertions import wait
from tests.support.factories import body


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

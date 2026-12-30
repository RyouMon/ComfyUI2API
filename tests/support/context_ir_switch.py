from __future__ import annotations

import pytest

from comfyui2api.workflows.variants import variant_id
from tests.support.assertions import wait
from tests.support.factories import body, setup_ir

MODEL = "test-image"

CONFIG = f"/admin/video-models/{MODEL}"

LOCAL = variant_id(MODEL, "local-test")


@pytest.fixture
def calls_after_disable(service, monkeypatch):
    client, _, app = service
    setup_ir(app)
    providers = ["local-test", "cloud"]
    selected = client.patch(CONFIG, json={"ir_provider_ids": providers})
    assert selected.status_code == 200, selected.text
    changed = client.patch(CONFIG, json={"context_ir_enabled": False})
    assert changed.status_code == 200, changed.text
    assert changed.json()["context_ir_enabled"] is False
    assert changed.json()["ir_provider_ids"] == providers
    calls = []

    async def complete(self, provider, messages, **options):
        calls.append(provider["id"])
        return '{"prompt":"rewritten by IR"}'

    monkeypatch.setattr(
        "comfyui2api.clients.llm.OpenAICompatibleClient.complete", complete
    )
    return calls


def generate(client, key, **overrides):
    response = client.post(
        "/v1/images/generations",
        json=body(**overrides),
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 202, response.text
    task = wait(client, response.json()["id"])
    assert task["status"] == "completed", task
    return task["id"]

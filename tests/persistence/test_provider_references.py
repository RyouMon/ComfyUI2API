import pytest

from tests.support.context_ir_switch import CONFIG, generate
from tests.support.factories import setup_ir


@pytest.mark.parametrize("enabled", [True, False])
def test_should_keep_explicit_selection_when_deleting_last_provider(
    service, monkeypatch, enabled
):
    client, _, app = service
    setup_ir(app)
    calls = []

    async def complete(self, provider, messages, **options):
        calls.append(provider["id"])
        return '{"prompt":"rewritten locally"}'

    monkeypatch.setattr(
        "comfyui2api.clients.llm.OpenAICompatibleClient.complete", complete
    )
    patch = {"ir_provider_ids": ["local-test"], "context_ir_enabled": enabled}
    client.patch(CONFIG, json=patch).raise_for_status()
    deleted = client.delete("/admin/llm-providers/local-test")
    assert deleted.status_code == 409 and "test-image" in deleted.text
    assert not app.state.admin.connection.in_transaction
    assert client.get(CONFIG).json()["ir_provider_ids"] == ["local-test"]
    if not enabled:
        client.patch(CONFIG, json={"context_ir_enabled": True}).raise_for_status()
    detail = client.get("/v1/models/test-image").json()
    assert detail["context_ir"]["provider_id"] == "local-test"
    generate(client, "explicit-local")
    assert calls == ["local-test"]


def test_should_allow_deletion_when_all_providers_are_explicitly_allowed(service):
    client, _, app = service
    setup_ir(app)
    client.patch(CONFIG, json={"ir_use_all": True}).raise_for_status()
    client.delete("/admin/llm-providers/local-test").raise_for_status()
    assert client.get(CONFIG).json()["ir_provider_ids"] == []

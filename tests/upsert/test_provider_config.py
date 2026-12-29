"""Configuration failures must leave the previous provider and all its models usable."""
import json
from unittest.mock import AsyncMock

import pytest

from media_gateway.llm import OpenAICompatibleClient

TABLE = "llm_providers"
URL = "/admin/llm-providers"


def provider():
    return {
        "id": "studio", "name": "Studio", "base_url": "https://llm.invalid/v1",
        "api_key": "fixture-key",
        "config_json": {
            "proxy_url": "http://proxy.invalid", "tls_verify": False,
            "extra": {"option": "custom"},
            "models": [{"model": "text", "max_tokens": 512}, "vision"],
        },
    }


@pytest.mark.parametrize("value", [
    '{"proxy_url":', "", " ", "not json", "[]", "null", None, 0, False,
    '{"unexpected": NaN}', '{"models":"[bad"}',
])
def test_invalid_config_cannot_overwrite_a_provider_or_rename_it(admin, value):
    admin.upsert(TABLE, provider())
    before = admin.get_raw(TABLE, "studio")
    with pytest.raises(ValueError, match="JSON|模型"):
        admin.upsert(TABLE, {
            "id": "replacement", "config_json": value, "api_key": "changed", "name": "Changed",
        }, "studio")
    assert not admin.connection.in_transaction
    admin.close()
    admin.open()
    assert admin.get_raw(TABLE, "studio") == before
    assert admin.get_raw(TABLE, "replacement") is None


@pytest.mark.parametrize(("method", "path", "code"), [
    ("POST", URL, "CONFIG_INVALID"),
    ("PATCH", f"{URL}/studio", "CONFIG_INVALID"),
    ("PUT", f"{URL}/studio", "CONFIG_INVALID"),
    ("POST", f"{URL}/test", "LLM_CONFIG_INVALID"),
])
def test_provider_http_rejects_malformed_configuration_before_writing_or_sending(
    service, monkeypatch, method, path, code,
):
    client, _, app = service
    admin = app.state.admin
    probe = AsyncMock()
    monkeypatch.setattr(OpenAICompatibleClient, "complete", probe)
    invalid = {**provider(), "model": "text", "config_json": '{"proxy_url":"do-not-echo"'}
    if path != URL:
        assert client.post(URL, json=provider()).status_code == 200
    before = admin.get_raw(TABLE, "studio")
    response = client.request(method, path, json=invalid)
    assert response.status_code == 422 and response.json()["detail"]["code"] == code
    probe.assert_not_awaited()
    assert "do-not-echo" not in response.text and "fixture-key" not in response.text
    assert admin.get_raw(TABLE, "studio") == before


@pytest.mark.parametrize("echo_model", [{}, {"model": "text"}])
def test_valid_encoded_config_and_partial_http_updates_keep_all_models_and_key(service, echo_model):
    client, _, app = service
    payload = provider()
    payload["config_json"] = json.dumps(payload["config_json"])
    created = client.post(URL, json=payload)
    assert created.status_code == 200
    models = created.json()["models"]
    assert [item["model"] for item in models] == ["text", "vision"]
    changed = client.patch(f"{URL}/studio", json={"name": "Edited"})
    assert changed.status_code == 200
    assert changed.json()["config_json"] == created.json()["config_json"]
    updated = client.patch(f"{URL}/studio", json={**echo_model, "config_json": {"tls_verify": True}})
    assert updated.status_code == 200
    assert updated.json()["config_json"] == {"tls_verify": True, "models": models}
    assert updated.json()["models"] == models
    assert updated.json()["api_key_configured"] and "fixture-key" not in updated.text
    assert app.state.admin.get_with_secrets(TABLE, "studio")["api_key"] == "fixture-key"


def test_bad_legacy_json_remains_readable_and_requires_explicit_repair(admin):
    admin.upsert(TABLE, provider())
    with admin.connection:
        admin.connection.execute("UPDATE llm_providers SET config_json='broken' WHERE id='studio'")
    assert admin.get(TABLE, "studio")["model"] == "text"
    before = admin.get_raw(TABLE, "studio")
    with pytest.raises(ValueError, match="JSON"):
        admin.upsert(TABLE, {"name": "Updated"}, "studio")
    assert admin.get_raw(TABLE, "studio") == before
    repaired = admin.upsert(TABLE, {"config_json": '{"models":["fixed"]}'}, "studio")
    assert repaired["model"] == "fixed"


@pytest.mark.parametrize(("method", "path", "content"), [
    ("POST", URL, b'{"id":"studio","config_json":'),
    ("PATCH", f"{URL}/studio", b"null"),
    ("POST", f"{URL}/test", b'{"id":"studio",'),
])
def test_non_object_or_truncated_http_body_is_a_client_error(service, method, path, content):
    client, _, app = service
    store = app.state.admin
    store.upsert(TABLE, provider())
    before = store.get_raw(TABLE, "studio")
    response = client.request(method, path, content=content, headers={"Content-Type": "application/json"})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "CONFIG_INVALID"
    assert store.get_raw(TABLE, "studio") == before


def test_connection_test_cannot_fall_back_to_defaults_for_corrupt_stored_json(service, monkeypatch):
    client, _, app = service
    store = app.state.admin
    store.upsert(TABLE, provider())
    with store.connection:
        store.connection.execute("UPDATE llm_providers SET config_json='broken' WHERE id='studio'")
    probe = AsyncMock()
    monkeypatch.setattr(OpenAICompatibleClient, "complete", probe)
    result = client.post(f"{URL}/test", json={"id": "studio"})
    assert result.status_code == 422 and result.json()["detail"]["code"] == "LLM_CONFIG_INVALID"
    probe.assert_not_awaited()


def test_connection_test_validates_the_submitted_directory_before_using_saved_model(service, monkeypatch):
    client, _, app = service
    store = app.state.admin
    store.upsert(TABLE, provider())
    before = store.get_raw(TABLE, "studio")
    probe = AsyncMock()
    monkeypatch.setattr(OpenAICompatibleClient, "complete", probe)
    rejected = client.post(f"{URL}/test", json={"id": "studio", "models": "[bad"})
    assert rejected.status_code == 422
    probe.assert_not_awaited()
    ok = client.post(f"{URL}/test", json={"id": "studio", "models": ["draft"]})
    assert ok.status_code == 200 and ok.json()["model"] == "draft"
    assert probe.await_args.args[0]["model"] == "draft"
    assert store.get_raw(TABLE, "studio") == before

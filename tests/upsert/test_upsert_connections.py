"""Connection settings persisted by AdminStore and the HTTP secret-field convention."""
import json

import pytest


def test_instance_normalizes_connection_and_only_clear_token_removes_secret(admin):
    table = "comfyui_instances"
    public = admin.upsert(table, {
        "id": " gpu ", "name": " Studio ", "base_url": " HTTPS://GPU:8188/Comfy/ ",
        "auth_mode": " Basic ", "auth_username": " worker ", "comfyui_token": "test-token",
        "proxy_url": " http://PROXY:8888/ ", "tls_verify": False,
    })
    assert public == admin.get(table, "gpu")
    assert (public["name"], public["base_url"]) == ("Studio", "https://gpu:8188/Comfy")
    assert (public["auth_mode"], public["auth_username"]) == ("basic", "worker")
    assert public["proxy_url"] == "http://proxy:8888" and public["tls_verify"] is False
    assert "comfyui_token" not in public and public["comfyui_token_configured"] is True
    assert "test-token" not in json.dumps(admin.list_comfyui_instances())

    for patch in ({"enabled": False}, {"comfyui_token": ""}):
        admin.upsert(table, patch, "gpu")
        assert admin.get_with_secrets(table, "gpu")["comfyui_token"] == "test-token"
    cleared = admin.upsert(table, {"clear_token": True, "comfyui_token": "ignored"}, "gpu")
    assert cleared["enabled"] is False and cleared["comfyui_token_configured"] is False
    assert admin.get_with_secrets(table, "gpu")["comfyui_token"] == ""


def test_provider_model_directory_and_secret_survive_partial_updates_and_reopen(admin):
    table = "llm_providers"
    public = admin.upsert(table, {
        "id": " llm ", "name": "Studio", "base_url": "http://models/v1", "api_key": "test-key",
        "models": [
            {"id": " org/vision ", "name": " Vision ", "max_tokens": "4096", "context_length": 8192},
            "org/vision", " text ",
        ],
        "config_json": '{"proxy_url":"HTTPS://PROXY:8080/","tls_verify":false,"custom":42}',
    })
    models = [
        {"model": "org/vision", "name": "Vision", "max_tokens": 4096, "context_length": 8192},
        {"model": "text", "name": "text"},
    ]
    assert public == admin.get(table, "llm")
    assert public["model"] == "org/vision" and public["models"] == models
    assert public["config_json"] == {
        "proxy_url": "https://proxy:8080", "tls_verify": False, "custom": 42, "models": models,
    }
    assert "api_key" not in public and public["api_key_configured"] is True
    assert "test-key" not in json.dumps(admin.list_llm_providers())
    admin.upsert(table, {"enabled": False}, "llm")
    admin.close()
    admin.open()
    stored = admin.get_with_secrets(table, "llm")
    assert stored["api_key"] == "test-key" and not stored["enabled"]
    assert stored["config_json"] == public["config_json"]


def test_blank_provider_key_preserved_by_http_patch_but_cleared_by_direct_upsert(service):
    client, _, app = service
    admin = app.state.admin
    admin.upsert("llm_providers", {
        "id": "studio", "name": "Studio", "base_url": "http://models/v1",
        "model": "legacy", "api_key": "test-key",
    })
    response = client.patch("/admin/llm-providers/studio", json={"api_key": ""})
    assert response.status_code == 200 and response.json()["api_key_configured"] is True
    assert admin.get_with_secrets("llm_providers", "studio")["api_key"] == "test-key"
    cleared = admin.upsert("llm_providers", {"api_key": ""}, "studio")
    assert cleared["api_key_configured"] is False
    assert admin.get_with_secrets("llm_providers", "studio")["api_key"] == ""


@pytest.mark.parametrize(("table", "invalid"), [
    ("comfyui_instances", {"auth_mode": "custom"}),
    ("comfyui_instances", {"name": " "}),
    ("comfyui_instances", {"base_url": "https://user:pass@host/"}),
    ("comfyui_instances", {"auth_username": "user\rname"}),
    ("comfyui_instances", {"auth_mode": "basic", "auth_username": "   "}),
    ("comfyui_instances", {"comfyui_token": "invalid\ntoken"}),
    ("comfyui_instances", {"proxy_url": "http://proxy/path"}),
    ("llm_providers", {"config_json": []}),
    ("llm_providers", {"id": "invalid/id"}),
    ("llm_providers", {"models": [], "model": ""}),
    ("llm_providers", {"config_json": {"tls_verify": "false"}}),
    ("llm_providers", {"config_json": {"proxy_url": "http://proxy/path"}}),
    ("llm_providers", {"models": [{"model": "bad", "max_tokens": True}]}),
    ("llm_providers", {"models": [{"model": "bad", "context_length": 1.5}]}),
])
def test_invalid_patch_leaves_the_entire_stored_row_unchanged(admin, table, invalid):
    fields = {"api_key": "test-key", "model": "vision"} if table == "llm_providers" else {"comfyui_token": "test-token"}
    admin.upsert(table, {"id": "one", "name": "original", "base_url": "http://host", **fields})
    original = admin.get_raw(table, "one")
    with pytest.raises(ValueError):
        admin.upsert(table, {"name": "changed", **invalid}, "one")
    assert admin.get_raw(table, "one") == original
    assert not admin.connection.in_transaction

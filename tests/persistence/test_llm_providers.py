from __future__ import annotations

import json

import pytest

from tests.support.provider_config import TABLE, provider


@pytest.mark.parametrize(
    "value",
    [
        '{"proxy_url":',
        "",
        " ",
        "not json",
        "[]",
        "null",
        None,
        0,
        False,
        '{"unexpected": NaN}',
        '{"models":"[bad"}',
    ],
)
def test_should_prevent_overwrite_and_rename_when_configuration_is_invalid(
    admin, value
):
    admin.upsert(TABLE, provider())
    before = admin.get_raw(TABLE, "studio")
    with pytest.raises(ValueError, match="JSON|模型"):
        admin.upsert(
            TABLE,
            {
                "id": "replacement",
                "config_json": value,
                "api_key": "changed",
                "name": "Changed",
            },
            "studio",
        )
    assert not admin.connection.in_transaction
    admin.close()
    admin.open()
    assert admin.get_raw(TABLE, "studio") == before
    assert admin.get_raw(TABLE, "replacement") is None


def test_should_require_explicit_repair_when_legacy_json_is_corrupt(admin):
    admin.upsert(TABLE, provider())
    with admin.connection:
        admin.connection.execute(
            "UPDATE llm_providers SET config_json='broken' WHERE id='studio'"
        )
    assert admin.get(TABLE, "studio")["model"] == "text"
    before = admin.get_raw(TABLE, "studio")
    with pytest.raises(ValueError, match="JSON"):
        admin.upsert(TABLE, {"name": "Updated"}, "studio")
    assert admin.get_raw(TABLE, "studio") == before
    repaired = admin.upsert(TABLE, {"config_json": '{"models":["fixed"]}'}, "studio")
    assert repaired["model"] == "fixed"


def test_should_retain_directory_and_secret_when_reopening_after_partial_update(admin):
    table = "llm_providers"
    public = admin.upsert(
        table,
        {
            "id": " llm ",
            "name": "Studio",
            "base_url": "http://models/v1",
            "api_key": "test-key",
            "models": [
                {
                    "id": " org/vision ",
                    "name": " Vision ",
                    "max_tokens": "4096",
                    "context_length": 8192,
                },
                "org/vision",
                " text ",
            ],
            "config_json": '{"proxy_url":"HTTPS://PROXY:8080/","tls_verify":false,"custom":42}',
        },
    )
    models = [
        {
            "model": "org/vision",
            "name": "Vision",
            "max_tokens": 4096,
            "context_length": 8192,
        },
        {"model": "text", "name": "text"},
    ]
    assert public == admin.get(table, "llm")
    assert public["model"] == "org/vision" and public["models"] == models
    assert public["config_json"] == {
        "proxy_url": "https://proxy:8080",
        "tls_verify": False,
        "custom": 42,
        "models": models,
    }
    assert "api_key" not in public and public["api_key_configured"] is True
    assert "test-key" not in json.dumps(admin.list_llm_providers())
    admin.upsert(table, {"enabled": False}, "llm")
    admin.close()
    admin.open()
    stored = admin.get_with_secrets(table, "llm")
    assert stored["api_key"] == "test-key" and not stored["enabled"]
    assert stored["config_json"] == public["config_json"]


def test_should_preserve_blank_key_only_when_updating_via_http(service):
    client, _, app = service
    admin = app.state.admin
    admin.upsert(
        "llm_providers",
        {
            "id": "studio",
            "name": "Studio",
            "base_url": "http://models/v1",
            "model": "legacy",
            "api_key": "test-key",
        },
    )
    response = client.patch("/admin/llm-providers/studio", json={"api_key": ""})
    assert response.status_code == 200 and response.json()["api_key_configured"] is True
    assert admin.get_with_secrets("llm_providers", "studio")["api_key"] == "test-key"
    cleared = admin.upsert("llm_providers", {"api_key": ""}, "studio")
    assert cleared["api_key_configured"] is False
    assert admin.get_with_secrets("llm_providers", "studio")["api_key"] == ""


@pytest.mark.parametrize(
    ("table", "invalid"),
    [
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
    ],
)
def test_should_preserve_entire_row_when_patch_is_invalid(admin, table, invalid):
    fields = (
        {"api_key": "test-key", "model": "vision"}
        if table == "llm_providers"
        else {"comfyui_token": "test-token"}
    )
    admin.upsert(
        table, {"id": "one", "name": "original", "base_url": "http://host", **fields}
    )
    original = admin.get_raw(table, "one")
    with pytest.raises(ValueError):
        admin.upsert(table, {"name": "changed", **invalid}, "one")
    assert admin.get_raw(table, "one") == original
    assert not admin.connection.in_transaction

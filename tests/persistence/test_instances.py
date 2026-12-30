from __future__ import annotations

import json


def test_should_preserve_workflows_when_migrating_legacy_connections_twice(service):
    _, _, app = service
    admin = app.state.admin
    profile = admin.get_with_secrets("video_models", "test-image")
    workflow = profile["workflows_json"][0]
    legacy = [
        {
            **workflow,
            "id": "one",
            "comfyui_url": "http://legacy-one",
            "comfyui_token": "key-one",
        },
        {
            **workflow,
            "id": "two",
            "comfyui_url": "http://legacy-two",
            "comfyui_token": "key-two",
        },
    ]
    for item in legacy:
        item.pop("comfyui_instance_id", None)
    admin.connection.execute(
        "UPDATE video_models SET comfyui_instance_id=NULL,workflows_json=?,comfyui_url='http://legacy-one',comfyui_token='key-one' WHERE id='test-image'",
        (json.dumps(legacy),),
    )
    admin.connection.commit()
    admin.migrate_instances()
    resolved = admin.get_with_secrets("video_models", "test-image")
    assert [w["comfyui_url"] for w in resolved["workflows_json"]] == [
        "http://legacy-one",
        "http://legacy-two",
    ]
    assert [w["comfyui_token"] for w in resolved["workflows_json"]] == [
        "key-one",
        "key-two",
    ]
    stored = admin.get_raw("video_models", "test-image")
    assert stored["comfyui_url"] == stored["comfyui_token"] == ""
    assert (
        "key-one" not in stored["workflows_json"]
        and "legacy-one" not in stored["workflows_json"]
    )
    assert json.loads(stored["workflows_json"])[0]["comfyui_instance_id"] is None
    assert json.loads(stored["workflows_json"])[1]["comfyui_instance_id"]
    before = len(admin.list_comfyui_instances())
    admin.migrate_instances()
    assert len(admin.list_comfyui_instances()) == before
    second_id = resolved["workflows_json"][1]["comfyui_instance_id"]
    try:
        admin.delete("comfyui_instances", second_id)
        assert False, "workflow override must protect the instance"
    except ValueError:
        pass


import pytest

from tests.support.instance_tls import GPU, ROUTE, TABLE


def test_should_preserve_explicit_tls_flag_when_patch_omits_tls(service):
    client, _, app = service
    admin = app.state.admin
    created = client.post(ROUTE, json=GPU)
    assert created.status_code == 200 and created.json()["tls_verify"] is True
    for patch, expected in [
        ({"tls_verify": False}, False),
        ({"name": "Renamed"}, False),
        ({"tls_verify": True}, True),
    ]:
        result = client.patch(f"{ROUTE}/gpu", json=patch)
        assert result.status_code == 200 and result.json()["tls_verify"] is expected
        raw = admin.get_raw(TABLE, "gpu")
        assert raw["tls_verify"] == int(expected)
        assert raw["comfyui_token"] == GPU["comfyui_token"]


@pytest.mark.parametrize("invalid", ["false", "true", "", None, 0, 1, [], {}])
def test_should_reject_non_booleans_when_updating_tls(admin, invalid):
    admin.upsert(TABLE, {**GPU, "tls_verify": False})
    before = admin.get_raw(TABLE, "gpu")
    with pytest.raises(ValueError, match="TLS|tls_verify"):
        admin.upsert(
            TABLE,
            {"tls_verify": invalid, "clear_token": True, "name": "Changed"},
            "gpu",
        )
    assert admin.get_raw(TABLE, "gpu") == before
    assert not admin.connection.in_transaction


def test_should_retain_token_when_normalized_patch_omits_clear_flag(admin):
    table = "comfyui_instances"
    public = admin.upsert(
        table,
        {
            "id": " gpu ",
            "name": " Studio ",
            "base_url": " HTTPS://GPU:8188/Comfy/ ",
            "auth_mode": " Basic ",
            "auth_username": " worker ",
            "comfyui_token": "test-token",
            "proxy_url": " http://PROXY:8888/ ",
            "tls_verify": False,
        },
    )
    assert public == admin.get(table, "gpu")
    assert (public["name"], public["base_url"]) == ("Studio", "https://gpu:8188/Comfy")
    assert (public["auth_mode"], public["auth_username"]) == ("basic", "worker")
    assert public["proxy_url"] == "http://proxy:8888" and public["tls_verify"] is False
    assert "comfyui_token" not in public and public["comfyui_token_configured"] is True
    assert "test-token" not in json.dumps(admin.list_comfyui_instances())

    for patch in ({"enabled": False}, {"comfyui_token": ""}):
        admin.upsert(table, patch, "gpu")
        assert admin.get_with_secrets(table, "gpu")["comfyui_token"] == "test-token"
    cleared = admin.upsert(
        table, {"clear_token": True, "comfyui_token": "ignored"}, "gpu"
    )
    assert cleared["enabled"] is False and cleared["comfyui_token_configured"] is False
    assert admin.get_with_secrets(table, "gpu")["comfyui_token"] == ""

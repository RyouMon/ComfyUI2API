"""Keep the JSON boolean contract separate from SQLite's integer storage."""
import pytest

TABLE = "comfyui_instances"
ROUTE = "/admin/comfyui-instances"
GPU = {"id": "gpu", "name": "GPU", "base_url": "https://gpu.invalid", "comfyui_token": "fixture-token"}


def test_instance_tls_defaults_on_and_preserves_stored_false_across_partial_updates(service):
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
def test_instance_tls_rejects_explicit_non_booleans_without_mutating_connection(admin, invalid):
    admin.upsert(TABLE, {**GPU, "tls_verify": False})
    before = admin.get_raw(TABLE, "gpu")
    with pytest.raises(ValueError, match="TLS|tls_verify"):
        admin.upsert(TABLE, {"tls_verify": invalid, "clear_token": True, "name": "Changed"}, "gpu")
    assert admin.get_raw(TABLE, "gpu") == before
    assert not admin.connection.in_transaction


@pytest.mark.parametrize(("method", "invalid"), [("POST", "false"), ("PATCH", "false"), ("PUT", 0)])
def test_invalid_tls_is_a_configuration_error_and_never_writes_or_exposes_secrets(service, method, invalid):
    client, _, app = service
    admin = app.state.admin
    path = ROUTE
    if method != "POST":
        admin.upsert(TABLE, {**GPU, "tls_verify": False})
        path += "/gpu"
    before = admin.get_raw(TABLE, "gpu")
    result = client.request(method, path, json={
        **GPU, "tls_verify": invalid, "comfyui_token": "replacement-token", "name": "Changed",
    })
    assert result.status_code == 422
    assert result.json()["detail"]["code"] == "CONFIG_INVALID"
    assert "replacement-token" not in result.text and GPU["comfyui_token"] not in result.text
    assert admin.get_raw(TABLE, "gpu") == before

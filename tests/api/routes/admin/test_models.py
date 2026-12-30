from __future__ import annotations

import pytest

from tests.support.factories import setup_ir

URL = "/admin/video-models"

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"steps": {"type": "integer"}, "strength": {"type": "number"}},
}


def workflow(name, *parameters, enabled=True):
    inputs = {"text": "", "steps": 4, "strength": 1.0, "extra": 0}
    bindings = [{"key": "prompt", "node_id": "1", "field": "text"}]
    bindings.extend(
        {"key": f"parameters.{key}", "node_id": "1", "field": key} for key in parameters
    )
    return {
        "id": name,
        "enabled": enabled,
        "output_node_id": "2",
        "comfyui_url": "http://mock-comfy",
        "api_json": {
            "1": {"class_type": "Generator", "inputs": inputs},
            "2": {"class_type": "SaveVideo", "inputs": {"video": ["1", 0]}},
        },
        "input_bindings": bindings,
    }


def assert_invalid(response):
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "CONFIG_INVALID"


def test_should_keep_provider_order_when_editing_after_one_provider_is_disabled(service):
    client, _, app = service
    original = setup_ir(app)
    app.state.admin.upsert("llm_providers", {"enabled": False}, "cloud")
    url = f"{URL}/test-image"
    edit = {"description": "New description", "if_updated_at": original["updated_at"]}
    response = client.patch(url, json=edit)
    assert response.status_code == 200, response.text
    assert response.json()["ir_provider_ids"] == ["cloud", "local-test"]
    assert response.json()["description"] == edit["description"]
    assert client.patch(url, json=edit).status_code == 409

    def image_variants():
        catalog = client.get("/v1/models").json()["data"]
        return [item["id"] for item in catalog if item["base_model_id"] == "test-image"]

    assert image_variants() == ["test-image:ir:local-test"]

    # Explicit changes must still select enabled providers.
    assert_invalid(client.patch(url, json={"ir_provider_ids": ["local-test", "cloud"]}))
    app.state.admin.upsert("llm_providers", {"enabled": True}, "cloud")
    assert image_variants() == [
        "test-image:ir:cloud",
        "test-image:ir:local-test",
    ]


@pytest.fixture
def multi_model(service):
    client, _, app = service
    store = app.state.admin
    store.upsert("model_guides", {"name": "Guide"}, "guide")
    model = {
        "id": "multi",
        "name": "Multi",
        "context_ir_enabled": True,
        "ir_use_all": True,
        "config_json": {"guide_id": "guide", "parameters_schema": SCHEMA},
    }
    return client, store, model


@pytest.mark.parametrize("value", ['{"parameters_schema":', "[]", 1, None])
def test_should_reject_invalid_container_when_validating_model_configuration(
    service, value
):
    client, _, app = service
    store = app.state.admin
    before = store.get_raw("video_models", "test-image")
    assert_invalid(client.patch(f"{URL}/test-image", json={"config_json": value}))
    assert store.get_raw("video_models", "test-image") == before


@pytest.mark.parametrize(
    "schema",
    [
        pytest.param({**SCHEMA, "required": "steps"}, id="required-not-array"),
        pytest.param({**SCHEMA, "properties": []}, id="properties-not-object"),
        pytest.param(
            {"type": "array", "additionalProperties": False}, id="array-schema"
        ),
        True,
        False,
        None,
        0,
        pytest.param("", id="empty-string"),
        pytest.param("{}", id="json-string"),
        pytest.param([], id="empty-array"),
        pytest.param({}, id="empty-object"),
    ],
)
def test_should_keep_original_model_when_schema_patch_fails(service, schema):
    client, _, app = service
    store = app.state.admin
    before = store.get_raw("video_models", "test-image")
    config = store.get("video_models", "test-image")["config_json"]
    response = client.patch(
        f"{URL}/test-image",
        json={
            "name": "Changed",
            "config_json": {**config, "parameters_schema": schema},
        },
    )
    assert_invalid(response)
    assert store.get_raw("video_models", "test-image") == before


@pytest.mark.parametrize(
    "config",
    [
        pytest.param({}, id="omitted"),
        pytest.param(
            {"parameters_schema": {**SCHEMA, "properties": {}}},
            id="closed-empty-schema",
        ),
    ],
)
def test_should_allow_model_when_extensions_are_absent(service, config):
    client, _, app = service
    response = client.post(
        URL,
        json={
            "id": "plain",
            "name": "Plain",
            "context_ir_enabled": False,
            "config_json": config,
            "workflows": [workflow("only")],
        },
    )
    assert response.status_code == 200, response.text
    assert app.state.admin.get("video_models", "plain")["config_json"] == config


def test_should_reject_invalid_nested_schema_when_bindings_match(multi_model):
    client, store, model = multi_model
    schema = {**SCHEMA, "properties": {"steps": {"type": "unknown"}}}
    model["config_json"]["parameters_schema"] = schema
    response = client.post(URL, json={**model, "workflows": [workflow("one", "steps")]})
    assert_invalid(response)
    assert store.get_raw("video_models", "multi") is None


@pytest.mark.parametrize(
    "bindings",
    [
        [{"field": "steps"}],
        [{"key": "parameters.steps"}, {"key": "parameters.strength"}],
        [
            {"key": f"parameters.{key}", "field": key, "node_id": "1"}
            for key in ("steps", "strength", "steps")
        ],
    ],
)
def test_should_reject_bad_binding_when_workflow_is_file_based(multi_model, bindings):
    client, store, model = multi_model
    item = {
        "id": "old",
        "path": "offline.json",
        "comfyui_url": "http://mock-comfy",
        "input_bindings": bindings,
    }
    assert_invalid(client.post(URL, json={**model, "workflows": [item]}))
    assert store.get_raw("video_models", "multi") is None


@pytest.mark.parametrize(
    "workflows",
    [
        pytest.param(
            [workflow("one", "steps"), workflow("two", "strength")], id="split"
        ),
        pytest.param(
            [workflow("one", "steps"), workflow("draft", "strength", enabled=False)],
            id="disabled-cannot-supply-missing-binding",
        ),
        pytest.param(
            [
                workflow("one", "steps", "strength"),
                workflow("draft", "extra", enabled=False),
            ],
            id="disabled-cannot-add-undeclared-binding",
        ),
        pytest.param(
            [
                workflow("one", "steps", "strength", "extra"),
                workflow("two", "steps", "strength"),
            ],
            id="enabled-cannot-add-undeclared-binding",
        ),
    ],
)
def test_should_reject_entire_model_when_binding_is_invalid(multi_model, workflows):
    client, store, model = multi_model
    assert_invalid(client.post(URL, json={**model, "workflows": workflows}))
    assert store.get_raw("video_models", "multi") is None


def test_should_allow_incomplete_draft_when_workflow_is_disabled(multi_model):
    client, store, model = multi_model
    workflows = [
        workflow("one", "steps", "strength"),
        workflow("two", "strength", "steps"),
        workflow("draft", "steps", enabled=False),
    ]
    response = client.post(URL, json={**model, "workflows": workflows})
    assert response.status_code == 200, response.text
    before = store.get_raw("video_models", "multi")
    assert [w["enabled"] for w in store.get("video_models", "multi")["workflows"]] == [
        True,
        True,
        False,
    ]
    update = {
        "workflows": [{"id": "one"}, {"id": "two"}, {"id": "draft", "enabled": True}]
    }
    assert_invalid(client.patch(f"{URL}/multi", json=update))
    assert store.get_raw("video_models", "multi") == before


@pytest.mark.parametrize("key", ["bad id", "_bad", "x" * 121, "name:ir:test"])
def test_should_reject_invalid_id_when_registering_model(service, key):
    client, _, app = service
    model = app.state.admin.get("video_models", "test-image")
    res = client.post("/admin/video-models", json={**model, "id": key})
    assert res.status_code == 422
    assert app.state.admin.get("video_models", key) is None
    assert client.get("/v1/models").status_code == 200


@pytest.mark.parametrize("kind", ["img", None, 1, []])
def test_should_preserve_model_when_patching_unsupported_media_type(service, kind):
    client, _, app = service
    before = app.state.admin.get_raw("video_models", "test-image")
    res = client.patch(
        "/admin/video-models/test-image", json={"config_json": {"media_type": kind}}
    )
    assert res.status_code == 422
    assert app.state.admin.get_raw("video_models", "test-image") == before
    assert client.get("/v1/models").status_code == 200


def test_should_publish_model_when_id_uses_full_length_and_valid_separators(service):
    client, _, app = service
    model = app.state.admin.get("video_models", "test-image")
    key = "A.0-_:B" + "x" * 113
    res = client.post("/admin/video-models", json={**model, "id": key})
    assert res.status_code == 200, res.text
    assert client.get("/v1/models/" + key).json()["id"] == key


def test_should_return_conflict_when_editing_stale_model_snapshot(service):
    client, _, app = service
    url = "/admin/video-models/test-image"
    before = client.get(url).json()
    client.patch(url, json={"description": "other editor"}).raise_for_status()
    stale = client.patch(
        url, json={"name": "overwrite", "if_updated_at": before["updated_at"]}
    )
    assert stale.status_code == 409
    after = client.get(url).json()
    assert after["name"] == before["name"] and after["description"] == "other editor"
    current = client.patch(
        url, json={"name": "new name", "if_updated_at": after["updated_at"]}
    )
    assert current.status_code == 200 and current.json()["name"] == "new name"
    assert not app.state.admin.connection.in_transaction

"""Model parameters must be valid and usable by every selectable workflow."""

import pytest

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
        "id": name, "enabled": enabled, "output_node_id": "2", "comfyui_url": "http://mock-comfy",
        "api_json": {
            "1": {"class_type": "Generator", "inputs": inputs},
            "2": {"class_type": "SaveVideo", "inputs": {"video": ["1", 0]}},
        },
        "input_bindings": bindings,
    }


def assert_invalid(response):
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "CONFIG_INVALID"


@pytest.mark.parametrize("value", ['{"parameters_schema":', '[]', 1, None])
def test_invalid_config_container_cannot_bypass_schema_validation(service, value):
    client, _, app = service
    store = app.state.admin
    before = store.get_raw("video_models", "test-image")
    assert_invalid(client.patch(f"{URL}/test-image", json={"config_json": value}))
    assert store.get_raw("video_models", "test-image") == before


@pytest.mark.parametrize("schema", [
    pytest.param({**SCHEMA, "required": "steps"}, id="required-not-array"),
    pytest.param({**SCHEMA, "properties": []}, id="properties-not-object"),
    pytest.param({"type": "array", "additionalProperties": False}, id="array-schema"),
    True, False, None, 0, pytest.param("", id="empty-string"), pytest.param("{}", id="json-string"),
    pytest.param([], id="empty-array"), pytest.param({}, id="empty-object"),
])
def test_invalid_schema_patch_keeps_original_model(service, schema):
    client, _, app = service
    store = app.state.admin
    before = store.get_raw("video_models", "test-image")
    config = store.get("video_models", "test-image")["config_json"]
    response = client.patch(f"{URL}/test-image", json={
        "name": "Changed", "config_json": {**config, "parameters_schema": schema},
    })
    assert_invalid(response)
    assert store.get_raw("video_models", "test-image") == before


@pytest.mark.parametrize("config", [
    pytest.param({}, id="omitted"),
    pytest.param({"parameters_schema": {**SCHEMA, "properties": {}}}, id="closed-empty-schema"),
])
def test_model_without_extensions_still_accepted(service, config):
    client, _, app = service
    response = client.post(URL, json={
        "id": "plain", "name": "Plain", "context_ir_enabled": False,
        "config_json": config, "workflows": [workflow("only")],
    })
    assert response.status_code == 200, response.text
    assert app.state.admin.get("video_models", "plain")["config_json"] == config


@pytest.fixture
def multi_model(service):
    client, _, app = service
    store = app.state.admin
    store.upsert("model_guides", {"name": "Guide"}, "guide")
    model = {
        "id": "multi", "name": "Multi", "context_ir_enabled": True, "ir_use_all": True,
        "config_json": {"guide_id": "guide", "parameters_schema": SCHEMA},
    }
    return client, store, model


def test_invalid_nested_schema_rejected_even_with_matching_bindings(multi_model):
    client, store, model = multi_model
    schema = {**SCHEMA, "properties": {"steps": {"type": "unknown"}}}
    model["config_json"]["parameters_schema"] = schema
    response = client.post(URL, json={**model, "workflows": [workflow("one", "steps")]})
    assert_invalid(response)
    assert store.get_raw("video_models", "multi") is None


@pytest.mark.parametrize("bindings", [
    [{"field": "steps"}],
    [{"key": "parameters.steps"}, {"key": "parameters.strength"}],
    [{"key": f"parameters.{key}", "field": key, "node_id": "1"}
     for key in ("steps", "strength", "steps")],
])
def test_file_workflow_invalid_binding_data_is_a_validation_error(multi_model, bindings):
    client, store, model = multi_model
    item = {"id": "old", "path": "offline.json", "comfyui_url": "http://mock-comfy",
            "input_bindings": bindings}
    assert_invalid(client.post(URL, json={**model, "workflows": [item]}))
    assert store.get_raw("video_models", "multi") is None


@pytest.mark.parametrize("workflows", [
    pytest.param([workflow("one", "steps"), workflow("two", "strength")], id="split"),
    pytest.param([workflow("one", "steps"), workflow("draft", "strength", enabled=False)],
                 id="disabled-cannot-supply-missing-binding"),
    pytest.param([workflow("one", "steps", "strength"), workflow("draft", "extra", enabled=False)],
                 id="disabled-cannot-add-undeclared-binding"),
    pytest.param([workflow("one", "steps", "strength", "extra"), workflow("two", "steps", "strength")],
                 id="enabled-cannot-add-undeclared-binding"),
])
def test_invalid_bindings_reject_entire_model(multi_model, workflows):
    client, store, model = multi_model
    assert_invalid(client.post(URL, json={**model, "workflows": workflows}))
    assert store.get_raw("video_models", "multi") is None


def test_incomplete_draft_allowed_until_enabled(multi_model):
    client, store, model = multi_model
    workflows = [
        workflow("one", "steps", "strength"), workflow("two", "strength", "steps"),
        workflow("draft", "steps", enabled=False),
    ]
    response = client.post(URL, json={**model, "workflows": workflows})
    assert response.status_code == 200, response.text
    before = store.get_raw("video_models", "multi")
    assert [w["enabled"] for w in store.get("video_models", "multi")["workflows"]] == [True, True, False]
    update = {"workflows": [{"id": "one"}, {"id": "two"}, {"id": "draft", "enabled": True}]}
    assert_invalid(client.patch(f"{URL}/multi", json=update))
    assert store.get_raw("video_models", "multi") == before

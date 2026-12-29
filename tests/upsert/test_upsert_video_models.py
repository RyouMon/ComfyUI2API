"""Configuration contracts for model writes to a real, isolated control database."""
import json

import pytest

from media_gateway.model_variants import variants


@pytest.fixture(autouse=True)
def model_dependencies(admin):
    for name in ("first", "second", "disabled"):
        admin.upsert("llm_providers", {
            "name": name, "base_url": "https://unused.invalid", "model": "fixture",
            "enabled": name != "disabled",
        }, name)
    for name in ("guide", "disabled"):
        admin.upsert("model_guides", {"name": name, "enabled": name == "guide"}, name)
    for name in ("primary", "alternate", "replacement"):
        admin.upsert("comfyui_instances", {
            "name": name, "base_url": f"https://{name}.invalid/",
            "comfyui_token": f"[fixture {name}]",
        }, name)


def workflow(name="main", **overrides):
    return {
        "id": name, "path": f"{name}.json", "output_node_id": "2",
        "api_json": {
            "1": {"class_type": "Generator", "inputs": {"text": "", "steps": 4}},
            "2": {"class_type": "SaveVideo", "inputs": {"video": ["1", 0]}},
        },
        "input_bindings": [{"key": "prompt", "node_id": "1", "field": "text"}],
        **overrides,
    }


def model(**overrides):
    return {
        "id": "demo", "name": "Demo", "comfyui_instance_id": "primary",
        "workflows": [workflow()], "context_ir_enabled": True,
        "ir_provider_ids": ["second", "first", "second"],
        "config_json": {"guide_id": "guide", "default_prompt": "a vase"},
        **overrides,
    }


def test_provider_order_survives_patch_and_use_all_selects_only_enabled_providers(admin):
    saved = admin.upsert("video_models", model())
    assert saved["ir_provider_ids"] == ["second", "first"]
    assert saved["ir_provider_id"] == "second"
    renamed = admin.upsert("video_models", {"name": "Renamed"}, "demo")
    for field in ("config_json", "context_ir_enabled", "ir_provider_ids", "workflows", "created_at"):
        assert renamed[field] == saved[field]
    with pytest.raises(ValueError, match="至少选择一个 LLM"):
        admin.upsert("video_models", {"ir_provider_ids": []}, "demo")
    all_llms = admin.upsert("video_models", {"ir_use_all": True, "ir_provider_ids": ["disabled"]}, "demo")
    assert all_llms["ir_provider_id"] is None and all_llms["ir_provider_ids"] == []
    assert {option["provider_id"] for _, option in variants(admin)} == {"first", "second"}


def test_rename_secondary_provider_preserves_primary_and_unrelated_config_text(admin):
    config = '{ "guide_id": "guide", "default_prompt": "unmodified" }'
    admin.upsert("video_models", model(config_json=config))
    admin.upsert("llm_providers", {"id": "renamed"}, "first")
    saved = admin.get_raw("video_models", "demo")
    assert saved["ir_provider_id"] == "second"
    assert json.loads(saved["ir_provider_ids_json"]) == ["second", "renamed"]
    assert saved["config_json"] == config


@pytest.mark.parametrize(("patch", "message"), [
    ({"id": "demo:ir:second"}, "保留"),
    ({"ir_provider_ids": "first"}, "供应商 ID 数组"),
    ({"ir_provider_ids": ["first", " "]}, "供应商 ID 数组"),
    ({"workflows": [workflow(enabled=False)]}, "至少需要启用"),
    ({"workflows": [workflow(), workflow()]}, "非空且唯一"),
    ({"workflows": [workflow(output_node_id="bad")]}, "输出节点不存在"),
    ({"workflows": [workflow("a"), workflow("b")], "context_ir_enabled": False}, "只能配置一个"),
    ({"context_ir_enabled": False, "config_json": {"guide_id": "missing"}}, "模型指南不存在"),
    ({"config_json": {"guide_id": "disabled"}}, "已启用的模型指南"),
    ({"ir_provider_ids": ["first", "disabled"]}, "全部存在且已启用"),
    ({"config_json": {"guide_id": "guide", "generation": {"max_images": 10}}}, "max_images"),
    ({"comfyui_instance_id": "missing"}, "实例不存在"),
])
def test_rejects_inconsistent_model_settings(admin, patch, message):
    with pytest.raises(ValueError, match=message):
        admin.upsert("video_models", model(**patch))


def test_extension_schema_must_be_closed_and_match_bindings_in_both_directions(admin):
    schema = {"type": "object", "properties": {"steps": {"type": "integer"}}, "additionalProperties": False}
    config = {"guide_id": "guide", "parameters_schema": schema}
    graph = workflow()
    graph["input_bindings"].append({"key": "parameters.steps", "node_id": "1", "field": "steps"})
    saved = admin.upsert("video_models", model(config_json=config, workflows=[graph]))
    assert saved["config_json"]["parameters_schema"] == schema
    with pytest.raises(ValueError, match="additionalProperties=false"):
        admin.upsert("video_models", {"config_json": {
            **config, "parameters_schema": {**schema, "additionalProperties": True},
        }}, "demo")
    with pytest.raises(ValueError, match="逐一绑定"):
        admin.upsert("video_models", {"workflows": [workflow()]}, "demo")
    with pytest.raises(ValueError, match="逐一绑定"):
        admin.upsert("video_models", {"config_json": {
            **config, "parameters_schema": {**schema, "properties": {}},
        }}, "demo")


def test_legacy_patch_targets_first_workflow_while_summary_tracks_first_enabled(admin):
    saved = admin.upsert("video_models", model(workflows=[workflow("a", enabled=False), workflow("b")]))
    graph = {"9": {"class_type": "SaveVideo", "inputs": {"caption": ""}}}
    patched = admin.upsert("video_models", {
        "workflow_path": "new.json", "output_node_id": "9", "api_json": json.dumps(graph),
        "input_bindings": [{"key": "prompt", "nodeId": "9", "field": "caption"}],
    }, "demo")
    first, second = patched["workflows"]
    assert not first["enabled"] and second == saved["workflows"][1]
    assert (first["path"], first["output_node_id"]) == ("new.json", "9")
    assert json.loads(first["api_json"]) == graph
    assert first["input_bindings"] == [{"key": "prompt", "node_id": "9", "field": "caption", "label": "prompt"}]
    assert (patched["workflow_path"], patched["output_node_id"]) == ("b.json", "2")
    enabled = admin.upsert("video_models", {"workflows": [{"id": "a", "enabled": True}, {"id": "b"}]}, "demo")
    assert (enabled["workflow_path"], enabled["output_node_id"]) == ("new.json", "9")
    assert enabled["workflows"] == [{**first, "enabled": True}, second]


def test_instance_references_override_inline_credentials_and_follow_default_changes(admin):
    workflows = [
        workflow("a", comfyui_instance_id="primary", comfyui_url="https://ignored.invalid",
                 comfyui_token="[fixture ignored]"),
        workflow("b", comfyui_instance_id="alternate"),
    ]
    public = admin.upsert("video_models", model(workflows=workflows))
    raw = admin.get_raw("video_models", "demo")
    assert raw["comfyui_url"] == raw["comfyui_token"] == ""
    stored = json.loads(raw["workflows_json"])
    assert [w["comfyui_instance_id"] for w in stored] == [None, "alternate"]
    assert all("comfyui_url" not in w and "comfyui_token" not in w for w in stored)
    assert ".invalid" not in json.dumps(public) and "[fixture" not in json.dumps(public)
    assert admin.counts()["comfyui_instances"] == 3
    admin.upsert("video_models", {"comfyui_instance_id": "replacement"}, "demo")
    resolved = admin.get_with_secrets("video_models", "demo")["workflows_json"]
    assert [(w["comfyui_url"], w["comfyui_token"]) for w in resolved] == [
        ("https://replacement.invalid", "[fixture replacement]"),
        ("https://alternate.invalid", "[fixture alternate]"),
    ]


def test_workflow_defaults_from_file_and_explicit_annotations_on_update(admin, tmp_path):
    graph = {
        "8": {"class_type": "Text", "inputs": {"value": ""}},
        "7": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "demo"}},
    }
    path = tmp_path / "graph.json"
    path.write_text(json.dumps(graph), encoding="utf-8")
    saved = admin.upsert("video_models", model(workflows=[{"id": "a", "path": str(path)}]))
    item, = saved["workflows"]
    assert json.loads(item["api_json"]) == graph
    assert [b["key"] for b in item["input_bindings"]] == ["prompt", "filename_prefix"]
    graph["8"]["_meta"] = {"comfyui2api": {"value": "caption", "unknown": "missing"}}
    graph["9"] = graph.pop("7")
    saved = admin.upsert("video_models", {"workflows": [{"id": "b", "api_json": graph}]}, "demo")
    item, = saved["workflows"]
    assert item["output_node_id"] == "9"
    assert item["input_bindings"] == [{"key": "caption", "label": "caption", "node_id": "8", "field": "value"}]


def test_empty_bindings_persist_until_explicit_null_restores_inference(admin):
    graph = workflow()
    graph["api_json"]["1"]["_meta"] = {"comfyui2api": {"text": "caption"}}
    admin.upsert("video_models", model(workflows=[graph]))
    cleared = admin.upsert("video_models", {"input_bindings": []}, "demo")
    assert cleared["workflows"][0]["input_bindings"] == []
    edited = admin.upsert("video_models", {"name": "Renamed"}, "demo")
    assert edited["workflows"][0]["input_bindings"] == []
    restored = admin.upsert("video_models", {"input_bindings": None}, "demo")
    assert restored["workflows"][0]["input_bindings"] == [
        {"key": "caption", "label": "caption", "node_id": "1", "field": "text"},
    ]


@pytest.mark.parametrize(("binding", "message"), [
    ({"key": "other", "node_id": "1", "field": "missing"}, "输入字段不存在"),
    ({"key": "other", "node_id": "9", "field": "text"}, "输入绑定节点不存在"),
    ({"key": "prompt", "node_id": "1", "field": "text"}, "key 不能重复"),
])
def test_invalid_binding_patch_preserves_workflows(admin, binding, message):
    original = admin.upsert("video_models", model())
    graph = workflow()
    graph["input_bindings"].append(binding)
    with pytest.raises(ValueError, match=message):
        admin.upsert("video_models", {"workflows": [graph]}, "demo")
    assert admin.get("video_models", "demo") == original

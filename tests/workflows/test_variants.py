from __future__ import annotations

import asyncio
import json
import threading

from comfyui2api.workflows.variants import variant_id
from tests.support.assertions import wait
from tests.support.factories import body, setup_ir


def test_should_expand_only_public_variants_when_exporting_multi_provider_model(
    service,
):
    client, _, app = service
    setup_ir(app)
    models = [
        m
        for m in client.get("/v1/models").json()["data"]
        if m["base_model_id"] == "test-image"
    ]
    assert len(models) == 2
    assert {m["context_ir"]["provider_id"] for m in models} == {"cloud", "local-test"}
    assert {m["context_ir"]["execution"] for m in models} == {"online", "local"}
    assert (
        len(
            [
                m
                for m in client.get("/admin/bootstrap").json()["videoModels"]
                if m["id"] == "test-image"
            ]
        )
        == 1
    )
    for m in models:
        assert client.get("/v1/models/" + m["id"]).json() == m
    old = client.get("/v1/models/test-image").json()
    assert old["id"] == "test-image" and old["context_ir"]["provider_id"] == "cloud"
    text = client.get("/admin/export/toonflow.ts").text
    literal = text.split("  models: ", 1)[1].split(",\n  async generateImage", 1)[0]
    assert {m["id"] for m in json.loads(literal) if m["type"] == "image"} == {
        m["id"] for m in models
    }
    assert "models: MODEL_IDS.map" not in text
    app.state.admin.upsert("llm_providers", {"enabled": False}, "local-test")
    assert (
        client.get("/v1/models/" + variant_id("test-image", "local-test")).status_code
        == 404
    )
    assert (
        client.post(
            "/v1/images/generations",
            json=body(model=variant_id("test-image", "local-test")),
            headers={"Idempotency-Key": "disabled"},
        ).status_code
        == 422
    )
    assert (
        len(
            [
                m
                for m in client.get("/v1/models").json()["data"]
                if m["base_model_id"] == "test-image"
            ]
        )
        == 1
    )


def test_should_pin_llm_when_queued_model_configuration_changes(service, monkeypatch):
    client, _, app = service
    setup_ir(app)
    gate = threading.Event()
    seen = []

    async def fake_ir(**kwargs):
        seen.append(kwargs["model"]["ir_provider_id"])
        while not gate.is_set():
            await asyncio.sleep(0.01)
        return {**kwargs["normalized"], "context_ir_completed": True}, {
            "provider": kwargs["model"]["ir_provider_id"]
        }

    monkeypatch.setattr("comfyui2api.generation.manager.run_image_ir", fake_ir)
    try:
        tasks = []
        for i, pid in enumerate(("cloud", "local-test")):
            mid = variant_id("test-image", pid)
            r = client.post(
                "/v1/images/generations",
                json=body(model=mid),
                headers={"Idempotency-Key": "variant-" + str(i)},
            )
            assert r.status_code == 202, r.text
            tasks.append(r.json()["id"])
            saved = app.state.manager.get(tasks[-1])["request"]
            assert saved["ir_provider_id"] == pid
            assert saved["ir_model_snapshot"]["ir_provider_id"] == pid
            assert saved["model"] == mid and saved["base_model_id"] == "test-image"
        app.state.admin.upsert(
            "video_models", {"ir_provider_ids": ["cloud"]}, "test-image"
        )
    finally:
        gate.set()
    for task in tasks:
        assert wait(client, task)["status"] == "completed"
    assert sorted(seen) == ["cloud", "local-test"]
    assert len(app.state.manager.get(tasks[1])["output"]["assets"]) == 1


def test_should_accept_video_variant_when_querying_direct_catalog(service, monkeypatch):
    client, _, app = service

    async def hold(*args):
        pass

    monkeypatch.setattr(app.state.manager, "_process", hold)
    existing = app.state.admin.get("video_models", "minimaxh3")
    assert not existing["context_ir_enabled"]
    assert client.get("/v1/models/minimaxh3").json()["context_ir"]["enabled"] is False
    setup_ir(app)
    app.state.admin.upsert(
        "video_models",
        {
            "context_ir_enabled": True,
            "ir_provider_ids": ["cloud", "local-test"],
            "config_json": {**existing["config_json"], "guide_id": "guide"},
        },
        "minimaxh3",
    )
    mid = variant_id("minimaxh3", "local-test")
    r = client.post(
        "/v1/videos/generations",
        json={
            "model": mid,
            "content": [{"type": "text", "text": "a still landscape"}],
            "duration": 1,
            "resolution": "360P",
        },
        headers={"Idempotency-Key": "video-ir"},
    )
    assert r.status_code == 202, r.text
    assert (
        app.state.manager.get(r.json()["id"])["request"]["ir_provider_id"]
        == "local-test"
    )
    assert len(variant_id("a" * 120, "b" * 120)) == 120


import pytest

from tests.support.context_ir_switch import CONFIG, LOCAL, MODEL, generate


@pytest.mark.parametrize(
    "options",
    [{}, {"context_ir": True}, {"context_ir": False}],
    ids=["default", "on", "off"],
)
def test_should_avoid_provider_call_when_model_disables_ir(
    service, calls_after_disable, options
):
    client, backend, app = service
    task_id = generate(client, "direct", **options)
    assert calls_after_disable == []
    (graph,) = backend.jobs.values()
    assert graph["1"]["inputs"]["prompt"] == body()["prompt"]
    saved = app.state.manager.get(task_id)["request"]
    assert saved["context_ir_enabled"] is False
    assert all(
        saved.get(key) is None
        for key in ("ir_provider_id", "ir_model", "ir_model_snapshot")
    )
    assert app.state.admin.get_request_log(saved["request_log_id"])["mode"] == "direct"
    details = client.get(f"/v1/tasks/{task_id}/details").json()
    assert details["context_ir"]["status"] == "disabled"


def test_should_hide_execution_and_variants_when_ir_is_disabled(
    service, calls_after_disable
):
    client, _, _ = service
    models = client.get("/v1/models?type=image").json()["data"]
    (direct,) = [model for model in models if model["base_model_id"] == MODEL]
    assert direct["id"] == MODEL and client.get(f"/v1/models/{MODEL}").json() == direct
    assert client.get(f"/v1/models/{LOCAL}").status_code == 404
    cap = direct["context_ir"]
    assert cap["enabled"] is False and cap["visual_understanding"] is False
    assert cap["execution"] is None
    assert all(
        cap[key] is None for key in ("provider_id", "provider_name", "llm_model")
    )


def test_should_restore_order_and_opt_out_when_reenabling_ir(
    service, calls_after_disable
):
    client, _, _ = service
    restored = client.patch(CONFIG, json={"context_ir_enabled": True})
    assert restored.status_code == 200, restored.text
    models = client.get("/v1/models?type=image").json()["data"]
    variants = [m for m in models if m["base_model_id"] == MODEL]
    assert [m["id"] for m in variants] == [LOCAL, variant_id(MODEL, "cloud")]
    assert [m["context_ir"]["execution"] for m in variants] == ["local", "online"]
    generate(client, "base")
    generate(client, "variant", model=variants[1]["id"], context_ir=True)
    generate(client, "opt-out", model=LOCAL, context_ir=False)
    assert calls_after_disable == ["local-test", "cloud"]


@pytest.mark.parametrize("options", [{}, {"context_ir": False}], ids=["default", "off"])
def test_should_ignore_legacy_provider_when_seeded_video_disables_ir(
    mcp_env, monkeypatch, options
):
    client, _, app = mcp_env
    client.headers["Authorization"] = f"Bearer {app.state.settings.auth_api_key}"
    model = "minimaxh3-local-context-ir"
    assert client.get("/v1/models/minimaxh3").json()["context_ir"]["enabled"] is False
    assert (
        client.get(f"/v1/models/{model}").json()["context_ir"]["execution"] == "local"
    )
    changed = client.patch(
        f"/admin/video-models/{model}", json={"context_ir_enabled": False}
    )
    assert changed.status_code == 200, changed.text

    async def unexpected_ir(**kwargs):
        raise AssertionError("disabled video model invoked Context IR")

    monkeypatch.setattr("comfyui2api.generation.manager.run_context_ir", unexpected_ir)
    response = client.post(
        "/v1/videos/generations",
        headers={"Idempotency-Key": "direct-video"},
        json={
            "model": model,
            "content": [{"type": "text", "text": "a landscape"}],
            "duration": 1,
            "resolution": "360P",
            **options,
        },
    )
    assert response.status_code == 202, response.text
    task = wait(client, response.json()["id"])
    assert task["status"] == "completed", task.get("error")
    assert app.state.manager.get(task["id"])["request"]["context_ir_enabled"] is False

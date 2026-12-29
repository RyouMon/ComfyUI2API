"""An administrator's model switch governs both the public catalog and new tasks."""
import pytest
from test_mcp_server import mcp_env as mcp_env
from test_model_variants import setup_ir
from test_production_contract import body, wait

from media_gateway.model_variants import variant_id

MODEL = "test-image"
CONFIG = f"/admin/video-models/{MODEL}"
LOCAL = variant_id(MODEL, "local-test")


@pytest.fixture
def calls_after_disable(service, monkeypatch):
    client, _, app = service
    setup_ir(app)
    providers = ["local-test", "cloud"]
    selected = client.patch(CONFIG, json={"ir_provider_ids": providers})
    assert selected.status_code == 200, selected.text
    changed = client.patch(CONFIG, json={"context_ir_enabled": False})
    assert changed.status_code == 200, changed.text
    assert changed.json()["context_ir_enabled"] is False
    assert changed.json()["ir_provider_ids"] == providers
    calls = []

    async def complete(self, provider, messages, **options):
        calls.append(provider["id"])
        return '{"prompt":"rewritten by IR"}'

    monkeypatch.setattr("media_gateway.llm.OpenAICompatibleClient.complete", complete)
    return calls


def generate(client, key, **overrides):
    response = client.post("/v1/images/generations", json=body(**overrides), headers={"Idempotency-Key": key})
    assert response.status_code == 202, response.text
    task = wait(client, response.json()["id"])
    assert task["status"] == "completed", task
    return task["id"]


@pytest.mark.parametrize("options", [{}, {"context_ir": True}, {"context_ir": False}], ids=["default", "on", "off"])
def test_disabled_model_never_sends_the_prompt_to_a_retained_provider(service, calls_after_disable, options):
    client, backend, app = service
    task_id = generate(client, "direct", **options)
    assert calls_after_disable == []
    graph, = backend.jobs.values()
    assert graph["1"]["inputs"]["prompt"] == body()["prompt"]
    saved = app.state.manager.get(task_id)["request"]
    assert saved["context_ir_enabled"] is False
    assert all(saved.get(key) is None for key in ("ir_provider_id", "ir_model", "ir_model_snapshot"))
    assert app.state.admin.get_request_log(saved["request_log_id"])["mode"] == "direct"
    details = client.get(f"/v1/tasks/{task_id}/details").json()
    assert details["context_ir"]["status"] == "disabled"


def test_disabled_catalog_hides_variants_and_execution_mode(service, calls_after_disable):
    client, _, _ = service
    models = client.get("/v1/models?type=image").json()["data"]
    direct, = [model for model in models if model["base_model_id"] == MODEL]
    assert direct["id"] == MODEL and client.get(f"/v1/models/{MODEL}").json() == direct
    assert client.get(f"/v1/models/{LOCAL}").status_code == 404
    cap = direct["context_ir"]
    assert cap["enabled"] is False and cap["visual_understanding"] is False
    assert cap["execution"] is None
    assert all(cap[key] is None for key in ("provider_id", "provider_name", "llm_model"))


def test_reenable_restores_provider_order_base_alias_and_per_request_opt_out(service, calls_after_disable):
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


def test_mcp_generation_honors_the_same_model_switch(service, calls_after_disable):
    client, _, _ = service
    response = client.post("/mcp", json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "generate_image", "arguments": body(include_preview="none", wait=False)},
    })
    result = response.json()["result"]
    assert not result["isError"], result
    task = wait(client, result["structuredContent"]["task"]["id"])
    assert task["status"] == "completed"
    assert calls_after_disable == []


@pytest.mark.parametrize("options", [{}, {"context_ir": False}], ids=["default", "off"])
def test_seeded_local_video_switch_overrides_legacy_provider_id(mcp_env, monkeypatch, options):
    client, _, app = mcp_env
    client.headers["Authorization"] = f"Bearer {app.state.settings.auth_api_key}"
    model = "minimaxh3-local-context-ir"
    assert client.get("/v1/models/minimaxh3").json()["context_ir"]["enabled"] is False
    assert client.get(f"/v1/models/{model}").json()["context_ir"]["execution"] == "local"
    changed = client.patch(f"/admin/video-models/{model}", json={"context_ir_enabled": False})
    assert changed.status_code == 200, changed.text

    async def unexpected_ir(**kwargs):
        raise AssertionError("disabled video model invoked Context IR")

    monkeypatch.setattr("media_gateway.tasks.run_context_ir", unexpected_ir)
    response = client.post("/v1/videos/generations", headers={"Idempotency-Key": "direct-video"}, json={
        "model": model, "content": [{"type": "text", "text": "a landscape"}],
        "duration": 1, "resolution": "360P", **options,
    })
    assert response.status_code == 202, response.text
    task = wait(client, response.json()["id"])
    assert task["status"] == "completed", task.get("error")
    assert app.state.manager.get(task["id"])["request"]["context_ir_enabled"] is False

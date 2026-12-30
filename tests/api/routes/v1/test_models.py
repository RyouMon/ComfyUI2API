from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from comfyui2api.main import create_app
from tests.support.settings import make_settings


@pytest.mark.anyio
async def test_should_expose_valid_variants_when_provider_model_names_contain_slashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "comfyui2api.services.admin.read_official", lambda path: "official skill"
    )
    monkeypatch.setattr(
        "comfyui2api.prompting.skills.official.read_official",
        lambda path: "official skill",
    )
    settings = make_settings(tmp_path)
    app = create_app(
        settings,
        comfy_transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={})
        ),
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway"
        ) as client:
            response = await client.get("/v1/models")
            assert response.status_code == 200
            items = response.json()["data"]
            vision_variants = [
                item for item in items if "Vision" in item.get("name", "")
            ]
            assert vision_variants
            assert "/" not in vision_variants[0]["id"]
            from comfyui2api.workflows.variants import resolve_model

            resolved, option = resolve_model(app.state.admin, vision_variants[0]["id"])
            assert resolved is not None and option is not None
            assert (
                resolved["ir_model"]
                == "huihui-ai/Huihui-Qwen3.8-27B-abliterated_UD_Q8_K_XL_Vision"
            )


def test_should_isolate_corrupt_legacy_rows_when_listing_public_models(service):
    client, _, app = service
    admin = app.state.admin
    model = admin.get("video_models", "test-image")
    admin.upsert("video_models", {**model, "id": "legacy"})
    admin.upsert("video_models", {**model, "id": "legacy2"})
    with admin.connection:
        admin.connection.execute(
            "UPDATE video_models SET id='bad id' WHERE id='legacy'"
        )
        admin.connection.execute(
            """UPDATE video_models SET config_json='{"media_type": "img"}' WHERE id='legacy2'"""
        )
    latest = client.get("/v1/models")
    assert latest.status_code == 200
    public_ids = {item["id"] for item in latest.json()["data"]}
    assert "test-image" in public_ids and not public_ids.intersection(
        {"bad id", "legacy2"}
    )
    for key in ("bad id", "legacy2"):
        assert client.get("/v1/models/" + key).status_code == 404
        assert client.get("/admin/video-models/" + key).json()["configuration_error"]


def test_should_use_healthy_workflow_when_secondary_instance_is_disabled(service):
    from tests.support.assertions import wait
    from tests.support.factories import body, setup_ir

    client, _, app = service
    admin = app.state.admin
    base = setup_ir(app)
    admin.upsert(
        "comfyui_instances",
        {"id": "gpu", "name": "GPU", "base_url": "https://gpu.invalid"},
    )
    primary = base["workflows"][0]
    secondary = {**primary, "id": "secondary", "comfyui_instance_id": "gpu"}
    client.patch(
        "/admin/video-models/test-image", json={"workflows": [primary, secondary]}
    ).raise_for_status()
    client.patch(
        "/admin/comfyui-instances/gpu", json={"enabled": False}
    ).raise_for_status()
    details = client.get("/v1/models/test-image")
    assert details.status_code == 200
    expected = details.json()["workflows"]
    assert [w["id"] for w in expected] == [primary["id"]]
    variants = [
        m
        for m in client.get("/v1/models").json()["data"]
        if m["base_model_id"] == "test-image"
    ]
    assert variants and all(m["workflows"] == expected for m in variants)
    for ident, status in [(primary["id"], 202), ("secondary", 422)]:
        result = client.post(
            "/v1/images/generations",
            json=body(workflow_id=ident, context_ir=False),
            headers={"Idempotency-Key": "workflow-" + ident},
        )
        assert result.status_code == status, result.text
        if status == 202:
            assert wait(client, result.json()["id"])["status"] == "completed"

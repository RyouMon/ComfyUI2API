from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from media_gateway.admin_store import AdminStore
from media_gateway.main import create_app
from test_gateway import make_settings


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_seed_defaults_never_resurrects_deleted_or_edited_providers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("media_gateway.admin_store.read_official", lambda path: "official skill")
    settings = make_settings(tmp_path)
    admin = AdminStore(settings.db_path)
    admin.open()
    try:
        admin.seed_defaults(settings)
        initial_ids = {item["id"] for item in admin.list_llm_providers()}
        assert "local-huihui-qwen38-q6" in initial_ids
        assert "local-huihui-qwen38-vision" not in initial_ids

        # User edits kind and models on default local provider; restart must keep them.
        admin.upsert(
            "llm_providers",
            {
                "name": "本机 LocalAI",
                "kind": "openai_compatible",
                "models": [{"model": "qwen4-35b-a3b", "name": "Qwen4 35B", "max_tokens": 10000}],
            },
            "local-huihui-qwen38-q6",
        )
        admin.seed_defaults(settings)
        edited = admin.get_with_secrets("llm_providers", "local-huihui-qwen38-q6")
        assert edited is not None
        assert edited["name"] == "本机 LocalAI"
        assert edited["kind"] == "openai_compatible"
        assert [m["model"] for m in edited["models"]] == ["qwen4-35b-a3b"]
        assert admin.get("llm_providers", "local-huihui-qwen38-vision") is None

        # Even if user deletes every provider, restarting must not re-seed defaults.
        for item in admin.list_llm_providers():
            admin.delete("llm_providers", item["id"])
        assert admin.list_llm_providers() == []
        admin.seed_defaults(settings)
        assert admin.list_llm_providers() == []
    finally:
        admin.close()


def test_seed_defaults_on_upgraded_db_never_recreates_vision_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate an existing production DB upgrading without admin_meta rows."""
    monkeypatch.setattr("media_gateway.admin_store.read_official", lambda path: "official skill")
    settings = make_settings(tmp_path)
    admin = AdminStore(settings.db_path)
    admin.open()
    try:
        admin.upsert(
            "llm_providers",
            {
                "id": "custom-localai",
                "name": "Custom LocalAI",
                "kind": "local",
                "base_url": "http://100.69.95.109:14000/v1",
                "model": "qwen4-35b-a3b",
                "enabled": True,
            },
        )
        admin.seed_defaults(settings)
        ids = [item["id"] for item in admin.list_llm_providers()]
        assert ids == ["custom-localai"]
    finally:
        admin.close()


@pytest.mark.anyio
async def test_llm_provider_create_rename_and_delete_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("media_gateway.admin_store.read_official", lambda path: "official skill")
    monkeypatch.setattr("media_gateway.official_skills.read_official", lambda path: "official skill")
    settings = make_settings(tmp_path)
    app = create_app(settings, comfy_transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))

    async with app.router.lifespan_context(app):
        admin = app.state.admin
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
            # Create provider via POST.
            created = await client.post(
                "/admin/llm-providers",
                json={
                    "id": "huihui-27b-q4",
                    "name": "huihui-27b-q4",
                    "kind": "local",
                    "base_url": "http://100.69.95.109:14000/v1",
                    "chat_path": "/chat/completions",
                    "api_key": "secret-token-123",
                    "models": [{"model": "huihui-27b-q4", "name": "huihui-27b-q4"}],
                    "enabled": True,
                },
            )
            assert created.status_code == 200
            assert created.json()["id"] == "huihui-27b-q4"

            # Duplicate ID via POST must return 409 instead of silently overwriting.
            dup = await client.post(
                "/admin/llm-providers",
                json={
                    "id": "huihui-27b-q4",
                    "name": "overwrite-attempt",
                    "base_url": "http://other/v1",
                    "model": "other",
                },
            )
            assert dup.status_code == 409

            # PATCH on nonexistent provider must return 404 instead of silently creating a clone.
            missing = await client.patch(
                "/admin/llm-providers/nonexistent-provider",
                json={"name": "ghost", "base_url": "http://other/v1", "model": "m"},
            )
            assert missing.status_code == 404

            # Attach provider to a generation model (both IR list and media_understanding).
            model_row = admin.list_video_models()[0]
            admin.connection.execute(
                "UPDATE video_models SET ir_provider_id = ?, ir_provider_ids_json = ?, config_json = ? WHERE id = ?",
                (
                    "huihui-27b-q4",
                    '["huihui-27b-q4","local-huihui-qwen38-q6"]',
                    '{"guide_id":"minimax-h3","media_understanding":{"vision_provider_id":"huihui-27b-q4"}}',
                    model_row["id"],
                ),
            )
            admin.connection.commit()

            # Rename via PATCH targeting old ID; omit api_key to preserve secret.
            renamed = await client.patch(
                "/admin/llm-providers/huihui-27b-q4",
                json={
                    "id": "mbp-m5max-localai",
                    "name": "MacBook Pro M5 Max LocalAI",
                    "kind": "local",
                    "base_url": "http://100.69.95.109:14000/v1",
                    "models": [{"model": "qwen4-35b-a3b", "name": "qwen4-35b-a3b", "max_tokens": 10000}],
                    "enabled": True,
                },
            )
            assert renamed.status_code == 200
            assert renamed.json()["id"] == "mbp-m5max-localai"
            assert renamed.json()["api_key_configured"] is True

            # Old ID must not remain behind as a stale duplicate, and secret must be preserved.
            assert admin.get("llm_providers", "huihui-27b-q4") is None
            stored = admin.get_with_secrets("llm_providers", "mbp-m5max-localai")
            assert stored is not None
            assert stored["api_key"] == "secret-token-123"
            assert [m["model"] for m in stored["models"]] == ["qwen4-35b-a3b"]

            # References on video_models must have followed the rename.
            refreshed_model = admin.get("video_models", model_row["id"])
            assert refreshed_model["ir_provider_id"] == "mbp-m5max-localai"
            assert refreshed_model["ir_provider_ids"] == ["mbp-m5max-localai", "local-huihui-qwen38-q6"]
            assert refreshed_model["config_json"]["media_understanding"]["vision_provider_id"] == "mbp-m5max-localai"

            # Renaming onto an already existing ID must return 409.
            collide = await client.patch(
                "/admin/llm-providers/mbp-m5max-localai",
                json={"id": "local-huihui-qwen38-q6", "models": [{"model": "qwen4-35b-a3b", "name": "qwen4-35b-a3b"}]},
            )
            assert collide.status_code == 409

            # Deleting a provider cleans up video_models references and survives restart.
            deleted = await client.delete("/admin/llm-providers/mbp-m5max-localai")
            assert deleted.status_code == 200
            assert deleted.json()["deleted"] is True
            after_delete_model = admin.get("video_models", model_row["id"])
            assert after_delete_model["ir_provider_id"] == "local-huihui-qwen38-q6"
            assert after_delete_model["ir_provider_ids"] == ["local-huihui-qwen38-q6"]
            assert "vision_provider_id" not in after_delete_model["config_json"]["media_understanding"]

            admin.seed_defaults(settings)
            assert admin.get("llm_providers", "mbp-m5max-localai") is None
            assert admin.get("llm_providers", "local-huihui-qwen38-vision") is None


@pytest.mark.anyio
async def test_multi_model_provider_with_slash_model_ids_serves_valid_v1_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("media_gateway.admin_store.read_official", lambda path: "official skill")
    monkeypatch.setattr("media_gateway.official_skills.read_official", lambda path: "official skill")
    settings = make_settings(tmp_path)
    app = create_app(settings, comfy_transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
            response = await client.get("/v1/models")
            assert response.status_code == 200
            items = response.json()["data"]
            vision_variants = [
                item for item in items if "Vision" in item.get("name", "")
            ]
            assert vision_variants
            assert "/" not in vision_variants[0]["id"]
            from media_gateway.model_variants import resolve_model

            resolved, option = resolve_model(app.state.admin, vision_variants[0]["id"])
            assert resolved is not None and option is not None
            assert resolved["ir_model"] == "huihui-ai/Huihui-Qwen3.8-27B-abliterated_UD_Q8_K_XL_Vision"


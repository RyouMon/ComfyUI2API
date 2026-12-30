from __future__ import annotations

from pathlib import Path

import pytest

from comfyui2api.services.admin import AdminStore
from tests.support.settings import make_settings


def test_should_preserve_deletions_and_edits_when_reseeding_providers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "comfyui2api.services.admin.read_official", lambda path: "official skill"
    )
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
                "models": [
                    {"model": "qwen4-35b-a3b", "name": "Qwen4 35B", "max_tokens": 10000}
                ],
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

        # Remove explicit assignments before deleting the entire directory.
        for model in admin.list_video_models():
            admin.delete("video_models", model["id"])
        # Even if user deletes every provider, restarting must not re-seed defaults.
        for item in admin.list_llm_providers():
            admin.delete("llm_providers", item["id"])
        assert admin.list_llm_providers() == []
        admin.seed_defaults(settings)
        assert admin.list_llm_providers() == []
    finally:
        admin.close()


def test_should_skip_removed_vision_provider_when_upgrading_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate an existing production DB upgrading without admin_meta rows."""
    monkeypatch.setattr(
        "comfyui2api.services.admin.read_official", lambda path: "official skill"
    )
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


import json


def test_should_preserve_configuration_when_default_model_was_removed(service):
    _, _, app = service
    admin = app.state.admin
    admin.connection.execute("DELETE FROM video_models WHERE id = 'minimaxh3'")
    admin.connection.commit()
    before = admin.connection.execute(
        "SELECT * FROM video_models ORDER BY id"
    ).fetchall()
    admin.seed_defaults(app.state.settings)
    assert (
        admin.connection.execute("SELECT * FROM video_models ORDER BY id").fetchall()
        == before
    )


import sqlite3
from contextlib import closing


@pytest.fixture
def reader(admin):
    with closing(sqlite3.connect(admin.path)) as connection:
        connection.row_factory = sqlite3.Row
        yield connection


def snapshot(connection):
    return {
        table: [
            dict(row)
            for row in connection.execute(f"SELECT * FROM {table} ORDER BY id")
        ]
        for table in ("comfyui_instances", "llm_providers", "video_models")
    }


def inline_model(**fields):
    return {
        "name": "Sample",
        "workflow_path": "legacy.json",
        "context_ir_enabled": False,
        "comfyui_url": "https://GPU.invalid/",
        "comfyui_token": "fixture-token",
        **fields,
    }


def test_should_rollback_legacy_instance_when_model_import_fails(admin, reader):
    admin.connection.execute("""
        CREATE TEMP TRIGGER reject_model BEFORE INSERT ON video_models
        WHEN EXISTS (SELECT 1 FROM comfyui_instances WHERE id = NEW.comfyui_instance_id)
        BEGIN SELECT RAISE(ABORT, 'instance already written'); END
    """)
    before = snapshot(reader)
    with pytest.raises(sqlite3.IntegrityError, match="instance already written"):
        admin.upsert("video_models", inline_model(), "one")
    assert not admin.connection.in_transaction
    assert snapshot(admin.connection) == snapshot(reader) == before

    admin.connection.execute("DROP TRIGGER reject_model")
    saved = admin.upsert("video_models", inline_model(), "one")
    other = admin.upsert(
        "video_models", inline_model(comfyui_url="https://gpu.invalid"), "two"
    )
    assert other["comfyui_instance_id"] == saved["comfyui_instance_id"]
    committed = snapshot(reader)
    (instance,) = committed["comfyui_instances"]
    assert instance["comfyui_token"] == "fixture-token"
    assert len(committed["video_models"]) == 2
    assert "fixture-token" not in json.dumps([saved, other, committed["video_models"]])


def test_should_restore_credentials_and_references_when_provider_rename_fails(
    admin, reader
):
    admin.upsert(
        "llm_providers",
        {
            "name": "Original",
            "base_url": "https://llm.invalid",
            "model": "m",
            "api_key": "fixture-key",
        },
        "old",
    )
    admin.upsert("video_models", inline_model(ir_provider_id="old"), "primary")
    media = {
        "vision_provider_id": "old",
        "asr_provider_id": "old",
        "other": "preserved",
    }
    admin.upsert(
        "video_models",
        inline_model(config_json={"media_understanding": media}),
        "media",
    )
    admin.upsert("video_models", inline_model(), "unrelated")
    before = snapshot(reader)
    # Fail on the second affected model regardless of SQLite's scan order.
    admin.connection.execute("""
        CREATE TEMP TRIGGER fail_second_reference BEFORE UPDATE ON video_models
        WHEN EXISTS (SELECT 1 FROM llm_providers WHERE id = 'new')
         AND EXISTS (SELECT 1 FROM video_models WHERE ir_provider_id = 'new'
                     OR json_extract(config_json, '$.media_understanding.asr_provider_id') = 'new')
        BEGIN SELECT RAISE(ABORT, 'one reference already changed'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="one reference already changed"):
        admin.upsert("llm_providers", {"id": "new", "api_key": "replacement"}, "old")
    assert not admin.connection.in_transaction
    assert snapshot(admin.connection) == snapshot(reader) == before

    admin.connection.execute("DROP TRIGGER fail_second_reference")
    admin.upsert("llm_providers", {"id": "new"}, "old")
    committed = snapshot(reader)
    (provider,) = committed["llm_providers"]
    assert (provider["id"], provider["api_key"]) == ("new", "fixture-key")
    rows = {row["id"]: row for row in committed["video_models"]}
    assert rows["primary"]["ir_provider_id"] == "new"
    assert json.loads(rows["primary"]["ir_provider_ids_json"]) == ["new"]
    assert json.loads(rows["media"]["config_json"])["media_understanding"] == {
        **media,
        "vision_provider_id": "new",
        "asr_provider_id": "new",
    }
    assert rows["unrelated"] == next(
        row for row in before["video_models"] if row["id"] == "unrelated"
    )

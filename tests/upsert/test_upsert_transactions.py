"""Fail after a related row has been written, then check both SQLite connections."""
import json
import sqlite3
from contextlib import closing

import pytest


@pytest.fixture
def reader(admin):
    with closing(sqlite3.connect(admin.path)) as connection:
        connection.row_factory = sqlite3.Row
        yield connection


def snapshot(connection):
    return {
        table: [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY id")]
        for table in ("comfyui_instances", "llm_providers", "video_models")
    }


def inline_model(**fields):
    return {
        "name": "Sample", "workflow_path": "legacy.json", "context_ir_enabled": False,
        "comfyui_url": "https://GPU.invalid/", "comfyui_token": "fixture-token", **fields,
    }


def test_model_failure_rolls_back_legacy_instance_and_repeat_import_deduplicates(admin, reader):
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
    other = admin.upsert("video_models", inline_model(comfyui_url="https://gpu.invalid"), "two")
    assert other["comfyui_instance_id"] == saved["comfyui_instance_id"]
    committed = snapshot(reader)
    instance, = committed["comfyui_instances"]
    assert instance["comfyui_token"] == "fixture-token"
    assert len(committed["video_models"]) == 2
    assert "fixture-token" not in json.dumps([saved, other, committed["video_models"]])


def test_failed_provider_rename_reverts_credentials_and_every_model_then_can_retry(admin, reader):
    admin.upsert("llm_providers", {
        "name": "Original", "base_url": "https://llm.invalid", "model": "m", "api_key": "fixture-key",
    }, "old")
    admin.upsert("video_models", inline_model(ir_provider_id="old"), "primary")
    media = {"vision_provider_id": "old", "asr_provider_id": "old", "other": "preserved"}
    admin.upsert("video_models", inline_model(config_json={"media_understanding": media}), "media")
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
    provider, = committed["llm_providers"]
    assert (provider["id"], provider["api_key"]) == ("new", "fixture-key")
    rows = {row["id"]: row for row in committed["video_models"]}
    assert rows["primary"]["ir_provider_id"] == "new"
    assert json.loads(rows["primary"]["ir_provider_ids_json"]) == ["new"]
    assert json.loads(rows["media"]["config_json"])["media_understanding"] == {
        **media, "vision_provider_id": "new", "asr_provider_id": "new",
    }
    assert rows["unrelated"] == next(row for row in before["video_models"] if row["id"] == "unrelated")

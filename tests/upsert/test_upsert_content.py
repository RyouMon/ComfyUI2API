"""Compatibility of the content tables written through AdminStore.upsert."""
import json
import sqlite3

import pytest


@pytest.mark.parametrize(("table", "extra"), [
    ("prompt_skills", {"slug": "style", "description": "Reusable style"}),
    ("system_prompts", {}),
])
def test_plain_content_filters_fields_and_preserves_unedited_values(admin, table, extra):
    values = {"name": "Style", "content": "  keep whitespace\n", **extra}
    saved = admin.upsert(table, {**values, "id": "  one  ", "system_prompt": "ignored"})
    assert saved["id"] == "one" and saved["enabled"] is True
    assert "system_prompt" not in saved
    edited = admin.upsert(table, {"enabled": False, "id": "other", "created_at": "ignored"}, "one")
    assert edited["enabled"] is False and edited["created_at"] == saved["created_at"]
    assert all(edited[key] == value for key, value in values.items())
    assert admin.get(table, "one") == edited and admin.get(table, "other") is None

    with pytest.raises(sqlite3.IntegrityError):
        admin.upsert(table, {"content": None}, "one")
    assert admin.get(table, "one") == edited
    assert admin.upsert(table, {"content": ""}, "one")["content"] == ""


def test_duplicate_skill_slug_rolls_back_the_whole_edit_and_releases_the_writer(admin):
    for slug in ("first", "second"):
        admin.upsert("prompt_skills", {"id": slug, "slug": slug, "name": slug, "content": "original"})
    with pytest.raises(sqlite3.IntegrityError):
        admin.upsert("prompt_skills", {"slug": "first", "content": "changed"}, "second")
    assert not admin.connection.in_transaction
    assert admin.get("prompt_skills", "second")["content"] == "original"
    assert admin.upsert("prompt_skills", {"slug": "third"}, "second")["slug"] == "third"


def test_guide_normalizes_legacy_json_and_preserves_packages_on_partial_update(admin):
    legacy = {"id": "style", "name": "Style", "content": "Keep this", "modes": ["text", "text"]}
    guide = admin.upsert("model_guides", {
        "name": "Guide", "system_prompt": "Original", "content": "ignored",
        "skills_json": json.dumps([legacy]),
    })
    assert guide["id"] and "content" not in guide
    skill, = guide["skills_json"]
    assert skill["format"] == "agent-skills/v1" and skill["modes"] == ["text"]
    assert skill["files"][0]["content"].endswith("Keep this")
    edited = admin.upsert("model_guides", {"description": "Updated"}, guide["id"])
    assert edited["system_prompt"] == "Original" and edited["description"] == "Updated"
    raw = admin.get_raw("model_guides", guide["id"])
    assert edited["skills_json"] == json.loads(raw["skills_json"]) == [skill]
    assert admin.upsert("model_guides", {"skills_json": []}, guide["id"])["skills_json"] == []


@pytest.mark.parametrize("invalid", [{"not": "an array"}, [{"name": "No ID"}]])
def test_invalid_skills_leave_the_guide_unchanged(admin, invalid):
    original = admin.upsert("model_guides", {"name": "Original"})
    with pytest.raises(ValueError, match="Skills"):
        admin.upsert("model_guides", {"name": "Changed", "skills_json": invalid}, original["id"])
    assert admin.get("model_guides", original["id"]) == original


def test_unsupported_tables_and_empty_filtered_payloads_are_rejected(admin):
    with pytest.raises(ValueError, match="不支持的配置类型"):
        admin.upsert("request_logs", {"status": "new"})
    with pytest.raises(ValueError, match="配置内容不能为空"):
        admin.upsert("system_prompts", {"id": "empty", "description": "ignored"})
    assert admin.get("system_prompts", "empty") is None

from __future__ import annotations

import json
import sqlite3

import pytest


@pytest.mark.parametrize(
    ("table", "extra"),
    [
        ("prompt_skills", {"slug": "style", "description": "Reusable style"}),
        ("system_prompts", {}),
    ],
)
def test_should_preserve_unedited_fields_when_filtering_plain_content(
    admin, table, extra
):
    values = {"name": "Style", "content": "  keep whitespace\n", **extra}
    saved = admin.upsert(table, {**values, "id": "  one  ", "system_prompt": "ignored"})
    assert saved["id"] == "one" and saved["enabled"] is True
    assert "system_prompt" not in saved
    edited = admin.upsert(
        table, {"enabled": False, "id": "other", "created_at": "ignored"}, "one"
    )
    assert edited["enabled"] is False and edited["created_at"] == saved["created_at"]
    assert all(edited[key] == value for key, value in values.items())
    assert admin.get(table, "one") == edited and admin.get(table, "other") is None

    with pytest.raises(sqlite3.IntegrityError):
        admin.upsert(table, {"content": None}, "one")
    assert admin.get(table, "one") == edited
    assert admin.upsert(table, {"content": ""}, "one")["content"] == ""


def test_should_release_writer_when_duplicate_slug_aborts_edit(admin):
    for slug in ("first", "second"):
        admin.upsert(
            "prompt_skills",
            {"id": slug, "slug": slug, "name": slug, "content": "original"},
        )
    with pytest.raises(sqlite3.IntegrityError):
        admin.upsert("prompt_skills", {"slug": "first", "content": "changed"}, "second")
    assert not admin.connection.in_transaction
    assert admin.get("prompt_skills", "second")["content"] == "original"
    assert admin.upsert("prompt_skills", {"slug": "third"}, "second")["slug"] == "third"


def test_should_preserve_skill_packages_when_normalizing_legacy_guide(admin):
    legacy = {
        "id": "style",
        "name": "Style",
        "content": "Keep this",
        "modes": ["text", "text"],
    }
    guide = admin.upsert(
        "model_guides",
        {
            "name": "Guide",
            "system_prompt": "Original",
            "content": "ignored",
            "skills_json": json.dumps([legacy]),
        },
    )
    assert guide["id"] and "content" not in guide
    (skill,) = guide["skills_json"]
    assert skill["format"] == "agent-skills/v1" and skill["modes"] == ["text"]
    assert skill["files"][0]["content"].endswith("Keep this")
    edited = admin.upsert("model_guides", {"description": "Updated"}, guide["id"])
    assert edited["system_prompt"] == "Original" and edited["description"] == "Updated"
    raw = admin.get_raw("model_guides", guide["id"])
    assert edited["skills_json"] == json.loads(raw["skills_json"]) == [skill]
    assert (
        admin.upsert("model_guides", {"skills_json": []}, guide["id"])["skills_json"]
        == []
    )


@pytest.mark.parametrize("invalid", [{"not": "an array"}, [{"name": "No ID"}]])
def test_should_preserve_guide_when_skills_are_invalid(admin, invalid):
    original = admin.upsert("model_guides", {"name": "Original"})
    with pytest.raises(ValueError, match="Skills"):
        admin.upsert(
            "model_guides", {"name": "Changed", "skills_json": invalid}, original["id"]
        )
    assert admin.get("model_guides", original["id"]) == original

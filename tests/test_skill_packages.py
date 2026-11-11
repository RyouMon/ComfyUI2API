import copy
import pytest
from media_gateway.skill_packages import bundle, materialize, normalise
from media_gateway.official_skills import SKILL_ID, read_official
from media_gateway.guides import presets


def package():
    return {"id": "custom", "name": "Custom", "files": [
        {"path": "SKILL.md", "content": "---\nname: custom\ndescription: Use this to rewrite a media prompt.\n---\nRead references when relevant."},
        {"path": "references/text.md", "content": "TEXT_SENTINEL", "modes": ["text"]},
        {"path": "references/edit.md", "content": "EDIT_SENTINEL", "modes": ["reference"]},
        {"path": "scripts/example.py", "content": "MUST_NOT_EXECUTE_OR_LOAD"},
        {"path": "assets/example.bin", "content": "AAEC", "encoding": "base64"},
    ]}


def test_generic_files_editing_modes_and_trace():
    skill = normalise(package())
    skill["files"][1]["content"] = "EDITED_TEXT_SENTINEL"
    text, trace = bundle([skill], {"mode": "text", "seconds": 1})
    assert "EDITED_TEXT_SENTINEL" in text
    assert "EDIT_SENTINEL" not in text
    assert "MUST_NOT_EXECUTE_OR_LOAD" not in text
    assert [f["path"] for f in trace[0]["files"]] == ["SKILL.md", "references/text.md"]
    assert len(trace[0]["files"][1]["sha256"]) == 64
    assert "EDIT_SENTINEL" in bundle([skill], {"mode": "reference"})[0]


def test_h3_migration_is_editable_and_id_independent():
    original = {"id": SKILL_ID, "name": "H3", "content": read_official("SKILL.md")}
    migrated = materialize(original)
    assert len(migrated["files"]) == 4
    assert migrated["files"][0]["content"] == original["content"]
    assert materialize(migrated) == migrated
    migrated["id"] = "user-created-h3"
    text, trace = bundle([migrated], {"mode": "reference", "seconds": 1})
    assert "references/ref-en.txt" in text
    assert "Requested duration: 1 seconds" in text
    assert trace[0]["official"] is True
    migrated["files"][2]["content"] = "USER_EDITED_REFERENCE"
    text, trace = bundle([migrated], {"mode": "reference", "seconds": 1})
    assert "USER_EDITED_REFERENCE" in text
    assert trace[0]["official"] is False
    assert materialize(migrated)["files"][2]["content"] == "USER_EDITED_REFERENCE"
    assert "USER_EDITED_REFERENCE" not in bundle([migrated], {"mode": "text"})[0]


@pytest.mark.parametrize('path', ['../escape.md', '/absolute.md', 'C:/file.md', 'a\\b.md', 'a/./b.md', 'CON', 'a/../b.md', 'trailing.'])
def test_invalid_paths_rejected(path):
    skill = package(); skill['files'][1]['path'] = path
    with pytest.raises(ValueError): normalise(skill)


def test_invalid_frontmatter_and_duplicate_files_rejected():
    skill = package(); skill['files'][0]['content'] = 'No YAML metadata'
    with pytest.raises(ValueError, match='frontmatter'): normalise(skill)
    skill = package(); skill['files'].append(copy.deepcopy(skill['files'][0]))
    skill['files'][-1]['path'] = 'skill.MD'
    with pytest.raises(ValueError, match='重复'): normalise(skill)
    skill = package(); skill['files'][4]['include_in_context'] = True
    with pytest.raises(ValueError, match='二进制'): normalise(skill)


def test_presets_and_legacy_text_remain_usable():
    for guide in presets():
        for skill in guide['skills_json']:
            normalise(skill)
    old = {"id": "legacy", "name": "旧技能", "content": "KEEP_ORIGINAL_BODY"}
    new = normalise(old)
    assert new['metadata']['description'] == '旧技能'
    assert 'KEEP_ORIGINAL_BODY' in new['files'][0]['content']


def test_saved_package_survives_readback_and_runtime(tmp_path):
    from media_gateway.admin_store import AdminStore
    store = AdminStore(tmp_path / 'admin.sqlite3')
    store.open()
    store.upsert('model_guides', {'id': 'test', 'name': 'Test guide', 'system_prompt': 'system', 'enabled': True, 'skills_json': [package()]})
    saved = store.get('model_guides', 'test')
    saved['skills_json'][0]['files'][1]['content'] = 'PERSISTED_USER_EDIT'
    store.upsert('model_guides', saved, 'test')
    loaded = store.get('model_guides', 'test')
    assert loaded['skills_json'][0]['files'][1]['content'] == 'PERSISTED_USER_EDIT'
    assert 'PERSISTED_USER_EDIT' in bundle(loaded['skills_json'], {'mode': 'text'})[0]
    store.close()

from comfyui2api.prompting.skills.official import SKILL_ID, read_official


def test_should_serve_official_asset_when_skill_and_filename_match(service):
    client, _, _ = service
    result = client.get(f"/admin/skills/{SKILL_ID}/files/SKILL.md")
    assert result.text == read_official("SKILL.md")
    assert client.get("/admin/skills/unknown/files/SKILL.md").status_code == 404

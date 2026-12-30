from comfyui2api.core import resources


def test_should_prefer_packaged_template_when_checkout_is_also_available(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(resources, "ASSETS", tmp_path)
    monkeypatch.setattr(resources, "project_root", lambda: tmp_path / "project")
    assert resources.default_template() == tmp_path / "project/workflow/API模板.json"
    dest = tmp_path / "default/API模板.json"
    dest.parent.mkdir()
    dest.write_text("{}")
    assert resources.default_template() == dest

from comfyui2api.core.config import Settings


def test_should_resolve_database_under_data_dir_when_not_overridden(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("DATABASE_PATH", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    settings = Settings.from_env()
    assert settings.db_path == tmp_path / "tasks.sqlite3"
    assert settings.task_dir("abc") == tmp_path / "tasks" / "abc"
    assert not settings.db_path.exists()

import pytest

from comfyui2api.persistence.tasks import TaskStore
from comfyui2api.services.admin import AdminStore
from scripts.migrate_media_storage import migrate
from tests.support.factories import png_data_url


def test_should_move_media_only_once_when_upgrading_sqlite(tmp_path):
    db = tmp_path / "tasks.sqlite3"
    admin = AdminStore(db)
    admin.open()
    store = TaskStore(db)
    store.open()
    payload = {"model": "m", "prompt": "cat", "images": [png_data_url(10, 13)]}
    store.create("a", payload)
    admin.create_request_log(
        model_id="m", mode="direct", input_data=payload, normalized=payload
    )
    store.close()
    admin.close()
    assert migrate(db, tmp_path) == {"tasks": 1, "request_logs": 1}
    assert migrate(db, tmp_path) == {"tasks": 0, "request_logs": 0}
    store.open()
    try:
        asset = store.get("a")["request"]["images"][0]
        assert (
            (tmp_path / "tasks/a" / asset["path"]).read_bytes().startswith(b"\x89PNG")
        )
    finally:
        store.close()


def test_should_leave_data_untouched_when_wal_has_active_frames(tmp_path):
    db = tmp_path / "tasks.sqlite3"
    (tmp_path / "tasks.sqlite3-wal").write_bytes(b"active")
    with pytest.raises(RuntimeError, match="WAL"):
        migrate(db, tmp_path)
    assert not db.exists()

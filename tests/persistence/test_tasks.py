from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from comfyui2api.persistence.tasks import TaskStore
from comfyui2api.workflows.normalization import VideoRequest, normalize_video_request
from tests.support.settings import make_settings


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_should_add_cancel_columns_when_opening_legacy_task_store(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            settings = make_settings(Path(raw))
            settings.db_path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(settings.db_path)
            try:
                connection.execute(
                    """
                    CREATE TABLE tasks (
                        id TEXT PRIMARY KEY, object TEXT NOT NULL, status TEXT NOT NULL,
                        progress INTEGER NOT NULL DEFAULT 0, model TEXT NOT NULL,
                        prompt TEXT NOT NULL, seconds REAL NOT NULL, request_json TEXT NOT NULL,
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, started_at TEXT,
                        completed_at TEXT, comfy_prompt_id TEXT, output_json TEXT,
                        video_path TEXT, error_code TEXT, error_message TEXT, stage TEXT
                    )
                    """
                )
                connection.commit()
            finally:
                connection.close()
            store = TaskStore(settings.db_path)
            store.open()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="schema migration test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_schema_migration", request)
                cancelled, changed = store.request_cancel(row["id"], "test")
                self.assertTrue(changed)
                self.assertEqual(cancelled["status"], "cancelling")
                self.assertIsNotNone(cancelled["cancellation"])
            finally:
                store.close()


from contextlib import closing

import pytest


@pytest.mark.parametrize(
    "method", ["create", "update", "update_if_active", "retry_failed", "request_cancel"]
)
def test_should_rollback_entire_write_when_task_event_insert_aborts(tmp_path, method):
    path = tmp_path / "tasks.sqlite3"
    task = {"model": "example", "prompt": "text"}
    store = TaskStore(path)
    store.open()
    try:
        if method != "create":
            store.create("job", task)
        if method == "retry_failed":
            store.update("job", status="failed")
        before = store.get("job"), store.events("job")
        store.connection.execute("""CREATE TRIGGER fail_event BEFORE INSERT ON task_events
            BEGIN SELECT RAISE(ABORT, 'event rejected'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="event rejected"):
            if method == "create":
                store.create("job", task)
            elif method == "request_cancel":
                store.request_cancel("job", "user")
            elif method == "retry_failed":
                store.retry_failed("job", request=task, comfy_prompt_id=None)
            else:
                getattr(store, method)("job", status="running")
        assert not store.connection.in_transaction
        assert before == (store.get("job"), store.events("job"))
        with closing(sqlite3.connect(path, timeout=0)) as other:
            other.execute("BEGIN IMMEDIATE")
            other.execute("DROP TRIGGER fail_event")
            other.commit()
        store.create("other", task)
        assert before == (store.get("job"), store.events("job"))
    finally:
        store.close()

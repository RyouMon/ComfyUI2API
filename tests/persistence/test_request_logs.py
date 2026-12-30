from __future__ import annotations

from comfyui2api.services.admin import AdminStore


def test_should_retain_newest_entries_when_logs_exceed_limit(tmp_path):
    store = AdminStore(tmp_path / "admin.sqlite3", request_log_max_entries=2)
    store.open()
    try:
        ids = [
            store.create_request_log(
                model_id="m", mode="direct", input_data={"n": i}, normalized={}
            )
            for i in range(3)
        ]
        assert store.counts()["requests"] == 2
        present = {
            row[0] for row in store.connection.execute("SELECT id FROM request_logs")
        }
        assert ids[0] not in present
        assert {ids[1], ids[2]} == present
    finally:
        store.close()


import sqlite3

import pytest

from tests.support.factories import body


@pytest.mark.parametrize("operation", ["INSERT", "UPDATE"])
def test_should_roll_back_and_release_connection_when_log_write_fails(
    tmp_path, operation
):
    store = AdminStore(tmp_path / "logs.sqlite3")
    store.open()
    try:
        fields = dict(model_id="m", mode="direct", input_data={}, normalized={})
        existing = store.create_request_log(**fields)
        store.connection.execute(
            f"CREATE TRIGGER fail_log AFTER {operation} ON request_logs "
            "BEGIN SELECT RAISE(FAIL, 'log write failed'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="log write failed"):
            if operation == "INSERT":
                store.create_request_log(**fields)
            else:
                store.update_request_log(existing, status="completed")
        assert not store.connection.in_transaction
        rows = store.connection.execute(
            "SELECT id, status FROM request_logs"
        ).fetchall()
        assert len(rows) == 1 and rows[0]["id"] == existing
        assert rows[0]["status"] != "completed"
    finally:
        store.close()


def test_should_prevent_task_acceptance_when_initial_log_insert_fails(service):
    client, backend, app = service
    connection = app.state.admin.connection
    connection.execute(
        "CREATE TEMP TRIGGER fail_insert AFTER INSERT ON request_logs "
        "BEGIN SELECT RAISE(FAIL, 'log insert failed'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="log insert failed"):
        client.post(
            "/v1/images/generations",
            json=body(),
            headers={"Idempotency-Key": "insert-failed"},
        )
    assert not connection.in_transaction
    assert connection.execute("SELECT COUNT(*) FROM request_logs").fetchone()[0] == 0
    assert connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
    assert not backend.jobs

import sqlite3

import pytest

from media_gateway.admin_store import AdminStore
from test_production_contract import body, service


@pytest.mark.parametrize("operation", ["INSERT", "UPDATE"])
def test_failed_log_write_rolls_back_and_releases_the_database(tmp_path, operation):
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
        rows = store.connection.execute("SELECT id, status FROM request_logs").fetchall()
        assert len(rows) == 1 and rows[0]["id"] == existing
        assert rows[0]["status"] != "completed"
    finally:
        store.close()


def test_log_insert_failure_prevents_task_acceptance(service):
    client, backend, app = service
    connection = app.state.admin.connection
    connection.execute(
        "CREATE TEMP TRIGGER fail_insert AFTER INSERT ON request_logs "
        "BEGIN SELECT RAISE(FAIL, 'log insert failed'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="log insert failed"):
        client.post("/v1/images/generations", json=body(), headers={"Idempotency-Key": "insert-failed"})
    assert not connection.in_transaction
    assert connection.execute("SELECT COUNT(*) FROM request_logs").fetchone()[0] == 0
    assert connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
    assert not backend.jobs

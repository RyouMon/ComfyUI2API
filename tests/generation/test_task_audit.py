from __future__ import annotations

from unittest.mock import patch

from comfyui2api.clients.comfyui import ComfyUIClient, ComfyUIError
from tests.support.assertions import wait
from tests.support.factories import body


def reject_audit_updates(app, *, terminal_only=False):
    """Fail real SQLite writes, including the transaction that holds the write lock."""
    condition = "WHEN NEW.status IN ('failed', 'completed')" if terminal_only else ""
    app.state.admin.connection.executescript(f"""
        CREATE TEMP TRIGGER reject_audit_update BEFORE UPDATE ON request_logs
        {condition}
        BEGIN
            SELECT RAISE(ABORT, 'sensitive audit details');
        END;
    """)


def submit(client, key):
    return client.post(
        "/v1/images/generations", json=body(), headers={"Idempotency-Key": key}
    )


def reject_generation():
    error = ComfyUIError("invalid graph", "COMFYUI_VALIDATION")
    return patch.object(ComfyUIClient, "submit", side_effect=error)


def test_should_schedule_once_when_audit_fails_during_creation_and_replay(
    service, caplog
):
    client, backend, app = service
    reject_audit_updates(app)
    accepted = submit(client, "log-outage")
    assert accepted.status_code == 202, accepted.text
    task_id = accepted.json()["id"]
    replay = submit(client, "log-outage")
    assert replay.status_code == 200
    assert replay.json()["id"] == task_id
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert wait(client, task_id)["status"] == "completed"
    assert len(backend.jobs) == 1
    assert not app.state.admin.connection.in_transaction
    assert task_id in caplog.text
    assert "IntegrityError" in caplog.text
    assert "sensitive audit details" not in caplog.text


def test_should_schedule_retry_without_restart_when_audit_is_unavailable(service):
    client, backend, app = service
    with reject_generation():
        task_id = submit(client, "retry-log-outage").json()["id"]
        assert wait(client, task_id)["status"] == "failed"
    reject_audit_updates(app)
    retry = client.post(f"/v1/tasks/{task_id}/retry")
    assert retry.status_code == 202, retry.text
    assert retry.json()["id"] == task_id
    assert wait(client, task_id)["status"] == "completed"
    assert len(backend.jobs) == 1
    assert not app.state.admin.connection.in_transaction


def test_should_link_log_on_next_update_when_initial_link_failed(service, monkeypatch):
    client, _, app = service
    admin = app.state.admin
    update = admin.update_request_log

    def fail_queued_update(log_id, **fields):
        if fields.get("status") == "queued":
            raise RuntimeError("temporary audit failure")
        update(log_id, **fields)

    monkeypatch.setattr(admin, "update_request_log", fail_queued_update)
    task_id = submit(client, "transient").json()["id"]
    assert wait(client, task_id)["status"] == "completed"
    (log,) = admin.list_request_logs()
    assert log["task_id"] == task_id
    assert log["status"] == "completed"


def test_should_preserve_failure_and_worker_when_terminal_audit_write_fails(service):
    client, backend, app = service
    reject_audit_updates(app, terminal_only=True)
    with reject_generation():
        task_id = submit(client, "first").json()["id"]
        failed = wait(client, task_id)
    assert failed["status"] == "failed"
    assert failed["error"]["code"] == "COMFYUI_VALIDATION"
    assert not app.state.admin.connection.in_transaction
    next_id = submit(client, "next").json()["id"]
    assert wait(client, next_id)["status"] == "completed"
    assert len(backend.jobs) == 1
    assert client.get(f"/v1/tasks/{task_id}").json()["status"] == "failed"

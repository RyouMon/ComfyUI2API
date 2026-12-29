from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest
from fastapi.testclient import TestClient

from media_gateway.admin_store import AdminStore
from media_gateway.main import create_app
from test_gateway import make_settings


def message(status="creating", **custom):
    return {
        "id": "reply",
        "threadId": "shared",
        "role": "assistant",
        "createdAt": "2026-11-15T00:00:00Z",
        "content": [{"type": "text", "text": status}],
        "metadata": {"custom": {"status": status, **custom}},
    }


USER = {**message(), "id": "user", "role": "user", "metadata": {"custom": {}}}


@pytest.fixture
def chat(tmp_path):
    app = create_app(make_settings(tmp_path), httpx.MockTransport(lambda _: httpx.Response(404)))
    with TestClient(app) as client:
        response = client.post(
            "/admin/chat/sessions/shared/messages/pair",
            json={"user": USER, "assistant": message()},
        )
        assert response.status_code == 200, response.text

        def patch(candidate):
            response = client.patch(
                "/admin/chat/sessions/shared/messages/reply", json={"message": candidate}
            )
            assert response.status_code == 200, response.text
            result = response.json()["message"]
            messages = client.get("/admin/chat/state").json()["messages"]
            assert next(m for m in messages if m["id"] == "reply") == result
            return result

        yield patch


@pytest.mark.parametrize("terminal", ["completed", "cancelled"])
def test_old_tab_cannot_undo_a_terminal_result_or_rebind_its_task(chat, terminal):
    progress = message("running", taskId="t", version=5, progress=60)
    chat(progress)
    final = message(terminal, taskId="t", version=6, outputs=[{"url": "/result"}])
    chat(final)
    for stale in (
        progress,
        message("running", taskId="t", version=7),
        message("failed", taskId="different", version=8),
        message("failed"),
    ):
        assert chat(stale) == final


def test_failed_result_can_resume_only_at_a_higher_version_of_the_same_task(chat):
    failed = message("failed", taskId="t", version=4, cancelRequested=True, error="timeout")
    chat(failed)
    assert chat(message("queued", taskId="t", version=4)) == failed
    assert chat(message("queued", taskId="other", version=5)) == failed
    resumed = message("queued", taskId="t", version=5)
    assert chat(resumed) == resumed
    assert chat(failed) == resumed


def test_old_clients_without_versions_can_finish_but_cannot_undo_completion(chat):
    chat(message("running", taskId="t"))
    final = message("completed", taskId="t")
    assert chat(final) == final
    assert chat(message("running", taskId="t")) == final


def test_legacy_failure_can_retry_with_first_version_but_cannot_drop_task_id(chat):
    failed = message("failed", taskId="t", cancelRequested=True)
    chat(failed)
    assert chat(message("queued", taskId="t")) == failed
    resumed = message("queued", taskId="t", version=1)
    assert chat(resumed) == resumed
    assert chat(message("running", version=2)) == resumed


def test_acceptance_and_late_progress_preserve_a_stop_requested_before_task_id(chat):
    chat(message(cancelRequested=True))
    accepted = chat(message("queued", taskId="t", version=1))
    assert accepted["metadata"]["custom"]["cancelRequested"] is True
    current = chat(message("running", taskId="t", version=3, progress=75))
    assert current["metadata"]["custom"]["cancelRequested"] is True
    assert chat(message("running", taskId="t", version=2, progress=10)) == current
    assert chat(message("running", taskId="t", progress=10)) == current


def test_concurrent_stop_and_poll_on_separate_database_connections_keep_both_changes(tmp_path):
    settings = make_settings(tmp_path)
    settings.ensure_directories()
    tab, peer = AdminStore(settings.db_path), AdminStore(settings.db_path)
    tab.open()
    peer.open()
    try:
        running = message("running", taskId="t", version=1, progress=10)
        tab.append_chat_pair("shared", USER, running, settings)
        start = Barrier(2)

        def submit(store, candidate):
            start.wait(timeout=10)
            store.update_chat_message("shared", "reply", candidate, settings)

        stop = message("running", taskId="t", version=1, progress=10, cancelRequested=True)
        poll = message("running", taskId="t", version=2, progress=50)
        with ThreadPoolExecutor(max_workers=2) as pool:
            stopping = pool.submit(submit, tab, stop)
            polling = pool.submit(submit, peer, poll)
            stopping.result()
            polling.result()
        expected = message("running", taskId="t", version=2, progress=50, cancelRequested=True)
        messages = peer.chat_state(settings)["messages"]
        assert next(m for m in messages if m["id"] == "reply") == expected
    finally:
        peer.close()
        tab.close()

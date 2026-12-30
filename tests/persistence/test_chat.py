from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest
from fastapi.testclient import TestClient

from comfyui2api.main import create_app
from comfyui2api.services.admin import AdminStore
from tests.support.settings import make_settings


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
    app = create_app(
        make_settings(tmp_path), httpx.MockTransport(lambda _: httpx.Response(404))
    )
    with TestClient(app) as client:
        response = client.post(
            "/admin/chat/sessions/shared/messages/pair",
            json={"user": USER, "assistant": message()},
        )
        assert response.status_code == 200, response.text

        def patch(candidate):
            response = client.patch(
                "/admin/chat/sessions/shared/messages/reply",
                json={"message": candidate},
            )
            assert response.status_code == 200, response.text
            result = response.json()["message"]
            messages = client.get("/admin/chat/state").json()["messages"]
            assert next(m for m in messages if m["id"] == "reply") == result
            return result

        yield patch


@pytest.mark.parametrize("terminal", ["completed", "cancelled"])
def test_should_preserve_terminal_result_when_stale_tab_changes_state_or_task(
    chat, terminal
):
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


def test_should_resume_failed_task_when_same_task_has_newer_version(chat):
    failed = message(
        "failed", taskId="t", version=4, cancelRequested=True, error="timeout"
    )
    chat(failed)
    assert chat(message("queued", taskId="t", version=4)) == failed
    assert chat(message("queued", taskId="other", version=5)) == failed
    resumed = message("queued", taskId="t", version=5)
    assert chat(resumed) == resumed
    assert chat(failed) == resumed


def test_should_keep_completion_when_legacy_update_lacks_version(chat):
    chat(message("running", taskId="t"))
    final = message("completed", taskId="t")
    assert chat(final) == final
    assert chat(message("running", taskId="t")) == final


def test_should_accept_retry_when_legacy_failure_receives_first_version(chat):
    failed = message("failed", taskId="t", cancelRequested=True)
    chat(failed)
    assert chat(message("queued", taskId="t")) == failed
    resumed = message("queued", taskId="t", version=1)
    assert chat(resumed) == resumed
    assert chat(message("running", version=2)) == resumed


def test_should_keep_stop_flag_when_acceptance_or_progress_arrives_late(chat):
    chat(message(cancelRequested=True))
    accepted = chat(message("queued", taskId="t", version=1))
    assert accepted["metadata"]["custom"]["cancelRequested"] is True
    current = chat(message("running", taskId="t", version=3, progress=75))
    assert current["metadata"]["custom"]["cancelRequested"] is True
    assert chat(message("running", taskId="t", version=2, progress=10)) == current
    assert chat(message("running", taskId="t", progress=10)) == current


def test_should_merge_progress_and_stop_when_connections_write_concurrently(tmp_path):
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

        stop = message(
            "running", taskId="t", version=1, progress=10, cancelRequested=True
        )
        poll = message("running", taskId="t", version=2, progress=50)
        with ThreadPoolExecutor(max_workers=2) as pool:
            stopping = pool.submit(submit, tab, stop)
            polling = pool.submit(submit, peer, poll)
            stopping.result()
            polling.result()
        expected = message(
            "running", taskId="t", version=2, progress=50, cancelRequested=True
        )
        messages = peer.chat_state(settings)["messages"]
        assert next(m for m in messages if m["id"] == "reply") == expected
    finally:
        peer.close()
        tab.close()


import base64
import json

from comfyui2api.persistence.chat import chat_media_task_id
from tests.support.factories import PNG_BYTES


def test_should_store_media_on_disk_when_sharing_sessions_between_devices(tmp_path):
    settings = make_settings(tmp_path)
    settings.ensure_directories()
    store = AdminStore(settings.db_path)
    store.open()
    try:
        data_url = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
        user = {
            "id": "user-1",
            "threadId": "chat-shared",
            "role": "user",
            "createdAt": "2026-11-15T00:00:00Z",
            "content": [{"type": "image", "image": data_url, "filename": "ref.png"}],
            "attachments": [
                {
                    "id": "asset-1",
                    "type": "image",
                    "name": "ref.png",
                    "content": [{"type": "image", "image": data_url}],
                }
            ],
            "metadata": {"custom": {}},
        }
        assistant = {
            "id": "assistant-1",
            "threadId": "chat-shared",
            "role": "assistant",
            "createdAt": "2026-11-15T00:00:01Z",
            "content": [{"type": "text", "text": "正在提交生成请求…"}],
            "metadata": {"custom": {"status": "creating"}},
        }

        store.append_chat_pair("chat-shared", user, assistant, settings)
        raw = store.connection.execute(
            "SELECT message_json FROM chat_messages ORDER BY id"
        ).fetchall()
        assert all(
            "data:image/" not in row[0] and "base64," not in row[0] for row in raw
        )
        stored = json.loads(
            store.connection.execute(
                "SELECT message_json FROM chat_messages WHERE id = 'assistant-1'"
            ).fetchone()[0]
        )
        assert stored["content"][0]["text"] == "正在提交生成请求…"
        stored_user = json.loads(
            store.connection.execute(
                "SELECT message_json FROM chat_messages WHERE id = 'user-1'"
            ).fetchone()[0]
        )
        reference = stored_user["content"][0]["image"]
        assert reference["type"] == "file"
        assert reference["path"].startswith("inputs/")
        media_path = (
            settings.task_dir(chat_media_task_id("chat-shared", "user-1"))
            / reference["path"]
        )
        assert media_path.read_bytes() == PNG_BYTES

        state = store.chat_state(settings)
        assert [thread["id"] for thread in state["threads"]] == ["chat-shared"]
        public_user = state["messages"][0]
        assert public_user["content"][0]["image"].startswith("/admin/chat/sessions/")

        updated = {**public_user, "metadata": {"custom": {"edited": True}}}
        store.update_chat_message("chat-shared", "user-1", updated, settings)
        stored_again = json.loads(
            store.connection.execute(
                "SELECT message_json FROM chat_messages WHERE id = 'user-1'"
            ).fetchone()[0]
        )
        assert stored_again["content"][0]["image"]["type"] == "file"
        assert "edited" in stored_again["metadata"]["custom"]
    finally:
        store.close()


def test_should_ignore_old_stop_when_same_task_has_started_new_attempt(chat):
    chat(message("running", taskId="t", version=7))
    chat(message("failed", taskId="t", version=8))
    chat(message("queued", taskId="t", version=9))
    latest = chat(message("running", taskId="t", version=11))
    assert (
        chat(message("running", taskId="t", version=7, cancelRequested=True)) == latest
    )
    assert (
        chat(
            message(
                "running",
                taskId="t",
                version=11,
                cancelRequested=True,
                cancelRequestedVersion=7,
            )
        )
        == latest
    )
    stopped = chat(message("queued", taskId="t", version=9, cancelRequested=True))
    assert stopped["metadata"]["custom"]["cancelRequested"]
    assert stopped["metadata"]["custom"]["version"] == 11


def test_should_reserve_writer_before_read_when_appending_from_independent_connections(
    tmp_path,
):
    settings = make_settings(tmp_path)
    settings.ensure_directories()
    tab = AdminStore(settings.db_path)
    peer = AdminStore(settings.db_path)
    tab.open()
    peer.open()
    try:
        tab.append_chat_pair("shared", USER, message(), settings)
        logs = [[], []]
        ready = Barrier(2)

        def append(store, i):
            store.connection.set_trace_callback(logs[i].append)
            ready.wait(timeout=3)
            store.append_chat_pair(
                "shared",
                {**USER, "id": f"user-{i}"},
                {**message(), "id": f"reply-{i}"},
                settings,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [
                pool.submit(append, store, i) for i, store in enumerate([tab, peer])
            ]
            for job in jobs:
                job.result()
        for log in logs:
            assert log[0].strip().upper() == "BEGIN IMMEDIATE"
        state = tab.chat_state(settings)
        ids = state["threads"][0]["messageIds"]
        assert len(ids) == len(set(ids)) == 6
        assert set(ids) == {row["id"] for row in state["messages"]}
    finally:
        tab.close()
        peer.close()

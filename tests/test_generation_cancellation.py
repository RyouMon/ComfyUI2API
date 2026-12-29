"""Cancellation contracts at the SQLite and ComfyUI boundaries."""
import asyncio

import httpx
import pytest
from test_gateway import make_settings

from media_gateway.comfy import ComfyUIClient
from media_gateway.storage import TaskStore
from media_gateway.tasks import TaskManager

pytestmark = pytest.mark.anyio
TASK = "tsk_cancel"
PID = "upstream-42"


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Backend:
    outcome = "confirmed"

    def __init__(self):
        self.calls = []

    async def __call__(self, request):
        path = request.url.path
        self.calls.append((request.method, path))
        if path == f"/api/jobs/{PID}/cancel":
            if self.outcome == "offline":
                raise httpx.ConnectError("offline", request=request)
            if self.outcome == "bad-ack":
                return httpx.Response(200, json={"cancelled": "yes"})
            return httpx.Response(200, json={"cancelled": self.outcome not in {"completed", "unknown"}})
        if path == f"/history/{PID}":
            status = {"completed": True, "status_str": "success"}
            return httpx.Response(200, json={PID: {"status": status}} if self.outcome == "completed" else {})
        if path == "/queue":
            queue = {"queue_running": [[1, "unrelated"]]}
            if self.outcome != "bad-queue":
                queue["queue_pending"] = [[2, PID]] if self.outcome == "active" else []
            return httpx.Response(200, json=queue)
        raise AssertionError(f"Unexpected ComfyUI request {request.method} {path}")


@pytest.fixture
async def running(tmp_path):
    settings = make_settings(tmp_path)
    backend = Backend()
    store = TaskStore(settings.db_path)
    manager = TaskManager(settings, store, ComfyUIClient(settings, transport=httpx.MockTransport(backend)))
    store.open()
    store.create(TASK, {"model": "test", "prompt": "test"})
    store.update(TASK, status="running", stage="generating", comfy_prompt_id=PID)
    try:
        yield manager, backend
    finally:
        await manager.stop()


@pytest.mark.parametrize(("outcome", "state", "code"), [
    ("completed", "completed_before_cancel", None),
    ("confirmed", "confirmed", None),
    ("offline", "error", "COMFYUI_UNAVAILABLE"),
    ("bad-ack", "error", "COMFYUI_PROTOCOL"),
    ("bad-queue", "error", "CANCEL_UNCONFIRMED"),
])
async def test_only_confirmed_stop_is_terminal(running, outcome, state, code):
    manager, backend = running
    backend.outcome = outcome
    row = await manager.cancel(TASK, "user")
    assert manager.get(TASK) == row
    remote = row["cancellation"]["comfyui"]
    assert (remote["state"], remote["prompt_id"], remote.get("code")) == (state, PID, code)
    assert backend.calls[0] == ("POST", f"/api/jobs/{PID}/cancel")
    if outcome == "confirmed":
        assert row["status"] == "cancelled" and row["stage"] == "finished" and row["completed_at"]
    else:
        assert row["status"] == "running" and row["stage"] == "generating"
        assert row["completed_at"] is None and row["comfy_prompt_id"] == PID


@pytest.mark.parametrize("outcome", ["active", "unknown"])
async def test_unconfirmed_stop_is_rechecked_in_background(running, monkeypatch, outcome):
    manager, backend = running
    backend.outcome = outcome
    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda delay: sleep(0))
    pending = await manager.cancel(TASK, "user")
    assert pending["status"] == "cancelling"
    assert pending["cancellation"]["comfyui"]["state"] == "pending"
    backend.outcome = "confirmed"

    async def observe():
        async for row in manager.watch(TASK):
            if row["status"] == "cancelled":
                return row

    final = await asyncio.wait_for(observe(), timeout=2)
    assert final["cancel_reason"] == "user"
    assert final["cancellation"]["comfyui"]["state"] == "confirmed"


async def test_startup_resumes_pending_stop_using_the_persisted_prompt_id(running):
    manager, backend = running
    manager.store.request_cancel(TASK, "before-restart")
    manager.store.close()
    await manager.start()
    await asyncio.wait_for(manager.queue.join(), timeout=2)
    row = manager.get(TASK)
    assert row["status"] == "cancelled"
    assert row["cancel_reason"] == "before-restart"
    assert backend.calls == [
        ("POST", f"/api/jobs/{PID}/cancel"), ("GET", f"/history/{PID}"), ("GET", "/queue"),
    ]


async def test_cancelling_the_http_caller_does_not_abandon_the_committed_stop(running, monkeypatch):
    manager, _ = running
    started = asyncio.Event()
    attempts = []

    async def cancel_job(pid):
        attempts.append(pid)
        if len(attempts) == 1:
            started.set()
            await asyncio.Event().wait()
        return True

    monkeypatch.setattr(manager.comfy, "cancel_job", cancel_job)
    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda delay: sleep(0))
    caller = asyncio.create_task(manager.cancel(TASK))
    await asyncio.wait_for(started.wait(), timeout=2)
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller

    async def observe():
        async for row in manager.watch(TASK):
            if row["status"] == "cancelled":
                return row

    final = await asyncio.wait_for(observe(), timeout=2)
    assert final["cancellation"]["comfyui"]["state"] == "confirmed"
    assert attempts == [PID, PID]

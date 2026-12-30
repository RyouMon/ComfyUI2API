from __future__ import annotations

import asyncio

import httpx
import pytest

from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.generation.manager import TaskManager
from comfyui2api.persistence.tasks import TaskStore
from tests.support.fakes.cancellation import PID, TASK, Backend
from tests.support.settings import make_settings


@pytest.fixture
async def running(tmp_path):
    settings = make_settings(tmp_path)
    backend = Backend()
    store = TaskStore(settings.db_path)
    manager = TaskManager(
        settings, store, ComfyUIClient(settings, transport=httpx.MockTransport(backend))
    )
    store.open()
    store.create(TASK, {"model": "test", "prompt": "test"})
    store.update(TASK, status="running", stage="generating", comfy_prompt_id=PID)
    try:
        yield manager, backend
    finally:
        await manager.stop()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("outcome", "state", "code"),
    [
        ("completed", "completed_before_cancel", None),
        ("confirmed", "confirmed", None),
        ("offline", "error", "COMFYUI_UNAVAILABLE"),
        ("bad-ack", "error", "COMFYUI_PROTOCOL"),
        ("bad-queue", "error", "CANCEL_UNCONFIRMED"),
    ],
)
async def test_should_finish_cancellation_only_when_backend_confirms_stop(
    running, outcome, state, code
):
    manager, backend = running
    backend.outcome = outcome
    row = await manager.cancel(TASK, "user")
    assert manager.get(TASK) == row
    remote = row["cancellation"]["comfyui"]
    assert (remote["state"], remote["prompt_id"], remote.get("code")) == (
        state,
        PID,
        code,
    )
    assert backend.calls[0] == ("POST", f"/api/jobs/{PID}/cancel")
    if outcome == "confirmed":
        assert (
            row["status"] == "cancelled"
            and row["stage"] == "finished"
            and row["completed_at"]
        )
    else:
        assert row["status"] == "running" and row["stage"] == "generating"
        assert row["completed_at"] is None and row["comfy_prompt_id"] == PID


@pytest.mark.anyio
@pytest.mark.parametrize("outcome", ["active", "unknown"])
async def test_should_monitor_pending_stop_when_backend_returns_ambiguous_receipt(
    running, monkeypatch, outcome
):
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


@pytest.mark.anyio
async def test_should_use_persisted_prompt_when_restarting_during_cancellation(running):
    manager, backend = running
    manager.store.request_cancel(TASK, "before-restart")
    manager.store.close()
    await manager.start()
    await asyncio.wait_for(manager.queue.join(), timeout=2)
    row = manager.get(TASK)
    assert row["status"] == "cancelled"
    assert row["cancel_reason"] == "before-restart"
    assert backend.calls == [
        ("POST", f"/api/jobs/{PID}/cancel"),
        ("GET", f"/history/{PID}"),
        ("GET", "/queue"),
    ]


@pytest.mark.anyio
async def test_should_continue_confirmation_when_http_caller_disconnects(
    running, monkeypatch
):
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


from unittest.mock import AsyncMock

from comfyui2api.clients.comfyui import ComfyUIError
from tests.support.factories import PNG, image_request


@pytest.mark.parametrize(
    ("outcome", "failed", "expected"),
    [
        ("completed", False, "completed"),
        ("confirmed", False, "cancelled"),
        ("offline", True, "failed"),
    ],
)
def test_should_resolve_pending_stop_when_result_arrives_during_cancellation(
    tmp_path, monkeypatch, outcome, failed, expected
):
    async def run():
        settings = make_settings(tmp_path)
        backend = Backend()
        backend.outcome = "active"
        client = ComfyUIClient(settings, transport=httpx.MockTransport(backend))
        manager = TaskManager(settings, TaskStore(settings.db_path), client)
        waiting, release, delivered = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def receive(prompt_id, **kwargs):
            assert prompt_id == PID
            waiting.set()
            await release.wait()
            delivered.set()
            if failed:
                raise ComfyUIError("unexpected backend failure", "COMFYUI_JOB_FAILED")
            return [PNG]

        client.submit = AsyncMock(return_value=PID)
        client.wait_for_video = AsyncMock(side_effect=receive)
        await manager.start()
        try:
            await manager.create(image_request(), task_id=TASK)
            await asyncio.wait_for(waiting.wait(), timeout=3)
            # Fast-forward only the first cancellation's queue checks.
            sleep = asyncio.sleep
            with monkeypatch.context() as patch:
                patch.setattr(asyncio, "sleep", lambda delay: sleep(0))
                pending = await manager.cancel(TASK)
            assert pending["status"] == "cancelling"
            assert pending["cancellation"]["comfyui"]["state"] == "pending"

            release.set()
            await asyncio.wait_for(delivered.wait(), timeout=3)
            backend.outcome = outcome
            await asyncio.wait_for(manager.cancel(TASK), timeout=3)
            await asyncio.wait_for(manager.queue.join(), timeout=3)

            final = manager.get(TASK)
            assert final["status"] == expected
            if expected == "completed":
                assert (
                    final["cancellation"]["comfyui"]["state"]
                    == "completed_before_cancel"
                )
                (asset,) = final["output"]["assets"]
                assert (
                    settings.task_dir(TASK) / asset["path"]
                ).read_bytes() == PNG.data
            else:
                assert final["output"] is None
                assert not (settings.task_dir(TASK) / "outputs/output-1.png").exists()
                if failed:
                    assert final["error_code"] == "COMFYUI_JOB_FAILED"
            client.submit.assert_awaited_once()
            client.wait_for_video.assert_awaited_once()
        finally:
            await manager.stop()

    asyncio.run(run())


def test_should_resume_existing_prompt_when_restart_finds_unconfirmed_stop(
    tmp_path, monkeypatch
):
    async def run():
        settings = make_settings(tmp_path)
        backend = Backend()
        backend.outcome = "active"
        client = ComfyUIClient(settings, transport=httpx.MockTransport(backend))
        client.submit = AsyncMock()
        client.wait_for_video = AsyncMock(return_value=[PNG])
        store = TaskStore(settings.db_path)
        store.open()
        store.create(TASK, image_request(inputs_prepared=True))
        store.update(TASK, status="running", comfy_prompt_id=PID)
        store.request_cancel(TASK, "before-restart")
        store.close()

        manager = TaskManager(settings, store, client)
        sleep = asyncio.sleep

        async def recheck(delay):
            # Advance the simulated backend only after the initial check timed out.
            if store.get(TASK)["cancellation"]["comfyui"]["state"] == "pending":
                backend.outcome = "completed"
            await sleep(0)

        monkeypatch.setattr(asyncio, "sleep", recheck)
        await manager.start()
        try:
            await asyncio.wait_for(manager.queue.join(), timeout=3)
            final = manager.get(TASK)
            assert final["status"] == "completed"
            assert (
                final["cancellation"]["comfyui"]["state"] == "completed_before_cancel"
            )
            client.submit.assert_not_awaited()
            client.wait_for_video.assert_awaited_once()
            assert client.wait_for_video.await_args.args[0] == PID
        finally:
            await manager.stop()

    asyncio.run(run())


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status", [{"completed": True, "status_str": "done"}, {"status_str": "success"}, {}]
)
async def test_should_collect_result_when_valid_history_wins_stop_race(running, status):
    manager, _ = running
    manager.comfy.history = AsyncMock(
        return_value={
            "status": status,
            "outputs": {"7": {"videos": [{"filename": "a.mp4"}]}},
        }
    )
    row = await manager.cancel(TASK)
    assert row["status"] == "running"
    assert row["cancellation"]["comfyui"]["state"] == "completed_before_cancel"


@pytest.mark.anyio
async def test_should_release_single_worker_when_recovered_cancellation_never_reaches_backend(
    running, monkeypatch
):
    manager, backend = running
    backend.outcome = "unknown"
    store = manager.store
    store.request_cancel(TASK, "original")
    store.update(TASK, cancel_requested_at="2000-01-01T00:00:00+00:00")
    store.create("next", image_request(inputs_prepared=True))
    store.close()
    manager.comfy.submit = AsyncMock(return_value="next-id")
    manager.comfy.wait_for_video = AsyncMock(return_value=[PNG])
    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda delay: sleep(0.001))
    await manager.start()
    await asyncio.wait_for(manager.queue.join(), timeout=2)
    row = manager.get(TASK)
    assert row["status"] == "failed" and row["error_code"] == "CANCEL_UNCONFIRMED"
    assert row["comfy_prompt_id"] == PID and row["cancel_reason"] == "original"
    assert manager.get("next")["status"] == "completed"
    manager.comfy.submit.assert_awaited_once()

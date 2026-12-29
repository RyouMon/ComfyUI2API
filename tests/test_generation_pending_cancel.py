"""An inconclusive cancellation must not strand an already downloaded result."""
import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from test_gateway import make_settings
from test_generation_cancellation import PID, TASK, Backend
from test_generation_outputs import PNG, image_request

from media_gateway.comfy import ComfyUIClient, ComfyUIError
from media_gateway.storage import TaskStore
from media_gateway.tasks import TaskManager


@pytest.mark.parametrize(("outcome", "failed", "expected"), [
    ("completed", False, "completed"),
    ("confirmed", False, "cancelled"),
    ("offline", True, "failed"),
])
def test_result_arrives_during_pending_cancel(tmp_path, monkeypatch, outcome, failed, expected):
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
                assert final["cancellation"]["comfyui"]["state"] == "completed_before_cancel"
                asset, = final["output"]["assets"]
                assert (settings.task_dir(TASK) / asset["path"]).read_bytes() == PNG.data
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


def test_restart_waits_for_pending_cancel_then_resumes_the_existing_prompt(tmp_path, monkeypatch):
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
            assert final["cancellation"]["comfyui"]["state"] == "completed_before_cancel"
            client.submit.assert_not_awaited()
            client.wait_for_video.assert_awaited_once()
            assert client.wait_for_video.await_args.args[0] == PID
        finally:
            await manager.stop()

    asyncio.run(run())

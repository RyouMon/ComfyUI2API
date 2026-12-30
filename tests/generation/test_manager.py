from __future__ import annotations

import asyncio
import base64
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path

import httpx

from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.generation.manager import TaskManager
from comfyui2api.persistence.tasks import TaskStore
from comfyui2api.workflows.normalization import VideoRequest, normalize_video_request
from tests.support.factories import PNG_BYTES
from tests.support.fakes.comfyui import MockComfy
from tests.support.settings import make_settings


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_should_finish_job_when_backend_accepts_media(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            transport = httpx.MockTransport(mock)
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=transport)
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="a reference video test",
                        duration=1,
                        ratio="16:9",
                        resolution="480P",
                        mode="reference",
                        images=[
                            {
                                "type": "base64",
                                "data": base64.b64encode(PNG_BYTES).decode(),
                                "mimeType": "image/png",
                            }
                        ],
                    ),
                    settings,
                )
                row = await manager.create(request)
                task_id = row["id"]
                deadline = asyncio.get_running_loop().time() + 10
                while asyncio.get_running_loop().time() < deadline:
                    current = manager.get(task_id)
                    if current and current["status"] in {"completed", "failed"}:
                        break
                    await asyncio.sleep(0.05)
                current = manager.get(task_id)
                self.assertIsNotNone(current)
                self.assertEqual(current["status"], "completed")
                self.assertTrue(current["comfy_prompt_id"])
                self.assertEqual(Path(current["video_path"]).read_bytes(), b"MOCK-MP4")
                self.assertGreaterEqual(len(mock.uploads), 1)
            finally:
                await manager.stop()

    async def test_should_target_one_prompt_when_cancellation_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="cancel target test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_cancel_target", request)
                prompt_id = str(uuid.uuid4())
                store.update(
                    row["id"],
                    status="in_progress",
                    comfy_prompt_id=prompt_id,
                    stage="polling",
                )
                first = await manager.cancel(row["id"])
                second = await manager.cancel(row["id"])
                self.assertEqual(first["status"], "cancelled")
                self.assertEqual(second["status"], "cancelled")
                self.assertEqual(mock.cancel_calls, [prompt_id])
                self.assertEqual(
                    second["cancellation"]["comfyui"]["state"], "confirmed"
                )
            finally:
                await manager.stop()

    async def test_should_skip_submission_when_queued_job_is_cancelled(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="queued cancel test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_queued_cancel", request)
                await manager.cancel(row["id"])
                await manager._process(row["id"])
                self.assertEqual(mock.prompt_submissions, 0)
                self.assertEqual(manager.get(row["id"])["status"], "cancelled")
            finally:
                await manager.stop()

    async def test_should_keep_running_when_event_subscriber_disconnects(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = replace(
                make_settings(tmp),
                event_poll_seconds=0.01,
                disconnect_cancel_grace_seconds=0.03,
            )
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="stream cancel test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_stream_cancel", request)
                prompt_id = str(uuid.uuid4())
                store.update(
                    row["id"],
                    status="in_progress",
                    comfy_prompt_id=prompt_id,
                    stage="polling",
                )
                stream = manager.watch(row["id"], cancel_on_disconnect=True)
                first = await anext(stream)
                self.assertEqual(first["status"], "in_progress")
                await stream.aclose()
                await asyncio.sleep(0.05)
                self.assertEqual(manager.get(row["id"])["status"], "in_progress")
                self.assertEqual(mock.cancel_calls, [])
            finally:
                await manager.stop()

    async def test_should_cancel_returned_prompt_when_stop_arrives_during_submission(
        self,
    ) -> None:
        class BlockingSubmitComfy(ComfyUIClient):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.submit_started = asyncio.Event()
                self.release_submit = asyncio.Event()
                self.generated_prompt_id = str(uuid.uuid4())

            async def submit(self, graph, prompt_id):
                self.submit_started.set()
                await self.release_submit.wait()
                return self.generated_prompt_id

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = BlockingSubmitComfy(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="submit race cancel test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = await manager.create(request)
                await asyncio.wait_for(comfy.submit_started.wait(), timeout=2)
                cancel_task = asyncio.create_task(manager.cancel(row["id"]))
                await asyncio.sleep(0.01)
                comfy.release_submit.set()
                cancelled = await asyncio.wait_for(cancel_task, 3)
                self.assertEqual(cancelled["status"], "cancelled")
                deadline = asyncio.get_running_loop().time() + 2
                while asyncio.get_running_loop().time() < deadline:
                    if mock.cancel_calls:
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(mock.cancel_calls, [comfy.generated_prompt_id])
                self.assertEqual(manager.get(row["id"])["status"], "cancelled")
            finally:
                comfy.release_submit.set()
                await manager.stop()


import sqlite3

import pytest


@pytest.mark.anyio
async def test_should_keep_worker_and_resolve_both_tasks_when_failure_write_is_locked(
    tmp_path, monkeypatch
):
    settings = make_settings(tmp_path)
    store = TaskStore(settings.db_path)
    manager = TaskManager(settings, store, ComfyUIClient(settings))
    await manager.start()
    blocker = sqlite3.connect(settings.db_path)
    entered = asyncio.Event()
    calls = []

    async def process(task):
        calls.append(task)
        store.update(task, status="completed")

    original = manager.fail_from_exception

    async def save(task, exc):
        try:
            await original(task, exc)
        finally:
            entered.set()

    monkeypatch.setattr(manager, "_process", process)
    monkeypatch.setattr(manager, "fail_from_exception", save)
    try:
        store.connection.execute("PRAGMA busy_timeout=10")
        for key in ["first", "second"]:
            await manager.create({"model": "test", "prompt": "text"}, task_id=key)
        blocker.execute("BEGIN IMMEDIATE")
        await asyncio.wait_for(entered.wait(), timeout=2)
        blocker.rollback()
        assert not manager._workers[0].done()
        await asyncio.wait_for(manager.queue.join(), timeout=3)
        assert store.get("first")["status"] == "failed"
        assert store.get("second")["status"] == "completed"
        assert calls == ["first", "second"]
    finally:
        blocker.close()
        await manager.stop()


def test_should_resume_cancellation_monitor_when_database_is_temporarily_busy(tmp_path, monkeypatch):
    import sqlite3
    from unittest.mock import AsyncMock, Mock

    settings = make_settings(tmp_path)
    manager = TaskManager(settings, TaskStore(settings.db_path), ComfyUIClient(settings))
    manager.get = Mock(side_effect=[sqlite3.OperationalError("busy"), {"status":"cancelling"}, {"status":"cancelled"}])
    manager.cancel = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    asyncio.run(manager._monitor_cancel("job"))
    manager.cancel.assert_awaited_once_with("job", "api_request")

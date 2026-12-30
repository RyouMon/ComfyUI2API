import asyncio

import pytest

from comfyui2api.generation.run import TaskRun
from comfyui2api.persistence.tasks import TaskStore
from tests.support.settings import make_settings


@pytest.mark.anyio
async def test_should_protect_terminal_checkpoint_when_worker_resumes_late(tmp_path):
    settings = make_settings(tmp_path)
    store = TaskStore(settings.db_path)
    store.open()
    try:
        request = {"model": "x", "prompt": "test"}
        store.create("t", request)
        run = TaskRun("t", request, settings, store, None, asyncio.Condition())
        run.request["prompt"] = "updated"
        assert run.save_request() and store.get("t")["request"]["prompt"] == "updated"
        store.update("t", status="cancelled")
        async with run.active() as row:
            assert row is None
        assert not run.update(status="running") and run.is_cancelled()
    finally:
        store.close()

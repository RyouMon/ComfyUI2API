from __future__ import annotations

import json

import pytest

from tests.support.assertions import wait_task
from tests.support.settings import make_settings


def test_should_reuse_existing_output_when_backend_finished_before_retry(env):
    client, backend, _, app = env
    # Simulate ComfyUI accepting a job, then disconnecting during polling while ComfyUI finishes it.
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "quiet lake",
            "ratio": "1:1",
            "resolution": "1MP",
        },
        headers={"Idempotency-Key": "harvest-finished-on-retry"},
    )
    assert res.status_code == 202
    tid = res.json()["id"]
    first = wait_task(client, tid)
    assert first["status"] == "completed"
    original_pid = next(iter(backend.completed_jobs))
    assert backend.submit_calls == 1

    # Simulate that the task had failed due to COMFYUI_UNAVAILABLE while ComfyUI already had original_pid in history.
    app.state.manager.store.update(
        tid,
        status="failed",
        stage="finished",
        error_code="COMFYUI_UNAVAILABLE",
        error_message="无法连接 ComfyUI",
        output_json=None,
        comfy_prompt_id=original_pid,
    )
    retried = client.post(f"/v1/tasks/{tid}/retry")
    assert retried.status_code == 202
    done = wait_task(client, tid)
    assert done["status"] == "completed", done
    assert (
        backend.submit_calls == 1
    )  # Harvested directly from /history/{pid}, no duplicate /prompt!


import asyncio
import sqlite3
from contextlib import closing
from unittest.mock import AsyncMock

from comfyui2api.clients.comfyui import ComfyOutput, ComfyUIClient, ComfyUIError
from comfyui2api.generation.manager import TaskManager
from comfyui2api.persistence.tasks import TaskStore

TASK_ID = "tsk_submission"


class Upstream(ComfyUIClient):
    def __init__(self, settings):
        super().__init__(settings)
        self.db = settings.db_path
        self.folder = settings.task_dir(TASK_ID)
        self.calls = []
        self.submit_error = None
        self.location = "missing"

    async def start(self):
        pass

    async def upload(self, path, subfolder):
        return {"filename": path.name}

    def receipt(self):
        return json.loads((self.folder / "submission.json").read_text(encoding="utf-8"))

    def checkpoint(self):
        # A separate reader can only see a PID that has actually been committed.
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute(
                "SELECT comfy_prompt_id, stage FROM tasks WHERE id=?", (TASK_ID,)
            ).fetchone()

    async def submit(self, graph, prompt_id):
        self.calls.append(("submit", prompt_id))
        self.at_submit = self.checkpoint(), self.receipt()
        if self.submit_error:
            raise ComfyUIError("upstream error", self.submit_error)
        return "assigned-by-server"

    async def history(self, prompt_id):
        self.calls.append(("history", prompt_id))
        self.lookup_id = prompt_id
        if self.location in ("success", "failed"):
            return {"status": {"status_str": self.location}}
        return {}

    async def queue_status(self):
        self.calls.append(("queue", self.lookup_id))
        queue = {"queue_running": [[1, "unrelated"]], "queue_pending": []}
        if self.location in queue:
            queue[self.location].append([2, self.lookup_id, {}])
        return queue

    async def wait_for_video(self, prompt_id, **kwargs):
        self.calls.append(("wait", prompt_id))
        self.at_wait = self.checkpoint()
        return [ComfyOutput("output.mp4", "", "output", "video/mp4", b"result")]


@pytest.fixture(params=["ordinary", "chunked"])
async def job(request, tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    backend = Upstream(settings)
    manager = TaskManager(settings, TaskStore(settings.db_path), backend)
    payload = {
        "model": "test",
        "media_type": "video",
        "prompt": "test",
        "inputs_prepared": True,
        "seed": 1,
        "seconds": 5,
        "width": 864,
        "height": 480,
        "output_node_id": "7",
        "workflow_api_json": {"7": {"class_type": "SaveVideo", "inputs": {}}},
    }
    if request.param == "chunked":
        # Resume at chunk 2 so both paths have exactly one outstanding submission.
        (backend.folder / "done.mp4").write_bytes(b"first")
        (backend.folder / "second.mp4").write_bytes(b"second")
        payload["video_chunks"] = [
            {"output_path": "done.mp4"},
            {"input_path": "second.mp4"},
        ]

    async def merge(paths, chunks, *, destination, **kwargs):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"".join(path.read_bytes() for path in paths))

    monkeypatch.setattr("comfyui2api.generation.manager.merge_upscaled_chunks", merge)
    monkeypatch.setattr(
        "comfyui2api.generation.manager.probe_video_info", AsyncMock(return_value=None)
    )
    await manager.start()
    try:
        yield manager, backend, payload
    finally:
        await manager.stop()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "location", "expected_calls", "failure"),
    [
        ("COMFYUI_TIMEOUT", "success", ["submit", "history", "wait"], None),
        (
            "COMFYUI_UNAVAILABLE",
            "queue_pending",
            ["submit", "history", "queue", "wait"],
            None,
        ),
        (
            "COMFYUI_TIMEOUT",
            "missing",
            ["submit", "history", "queue", "history"],
            "COMFYUI_UNAVAILABLE",
        ),
        ("COMFYUI_VALIDATION", "missing", ["submit"], "COMFYUI_VALIDATION"),
    ],
)
async def test_should_keep_receipt_without_resubmitting_when_submission_is_ambiguous(
    job,
    error,
    location,
    expected_calls,
    failure,
):
    manager, backend, payload = job
    backend.submit_error, backend.location = error, location
    await manager.create(payload, task_id=TASK_ID)
    await asyncio.wait_for(manager.queue.join(), timeout=5)
    row = manager.get(TASK_ID)
    assert row["error_code"] == failure, row["error_message"]
    assert row["status"] == ("failed" if failure else "completed")
    pid = backend.calls[0][1]
    assert pid and backend.calls == [(action, pid) for action in expected_calls]
    checkpoint, receipt = backend.at_submit
    assert checkpoint == (pid, "waiting_for_backend")
    assert receipt["status"] == "submitting"
    assert receipt["requested_prompt_id"] == pid
    assert receipt["submitted_at"]
    if "video_chunks" in payload:
        assert (receipt["chunk_index"], receipt["total_chunks"]) == (2, 2)
    else:
        assert receipt["iteration"] == 1
    if failure == "COMFYUI_UNAVAILABLE":
        assert row["comfy_prompt_id"] == pid
        assert backend.receipt()["status"] == "submission_unknown"
        assert backend.receipt()["error"] == "upstream error"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("location", "reuse", "check_queue"),
    [
        ("success", True, False),
        ("queue_running", True, True),
        ("failed", False, False),
        ("missing", False, True),
    ],
)
async def test_should_check_saved_prompt_when_retry_may_require_replacement(
    job, location, reuse, check_queue
):
    manager, backend, payload = job
    backend.location = location
    manager.store.create(TASK_ID, payload)
    manager.store.update(
        TASK_ID, status="failed", error_code="COMFYUI_TIMEOUT", comfy_prompt_id="saved"
    )
    await manager.retry(TASK_ID)
    await asyncio.wait_for(manager.queue.join(), timeout=5)
    row = manager.get(TASK_ID)
    assert row["status"] == "completed", row["error_message"]
    assert "verify_comfy_prompt_id" not in row["request"]
    expected = [("history", "saved")]
    if check_queue:
        expected.append(("queue", "saved"))
    if location == "missing":
        expected.append(("history", "saved"))
    if reuse:
        expected.append(("wait", "saved"))
    else:
        receipt = backend.receipt()
        new_pid = receipt["requested_prompt_id"]
        assert new_pid and new_pid != "saved"
        assert receipt["status"] == "accepted"
        assert receipt["prompt_id"] == "assigned-by-server"
        assert backend.at_wait == ("assigned-by-server", "generating")
        expected.extend([("submit", new_pid), ("wait", "assigned-by-server")])
    assert backend.calls == expected


@pytest.mark.anyio
async def test_should_recheck_history_when_prompt_finishes_between_queries(job):
    manager, backend, payload = job
    backend.history = AsyncMock(side_effect=[{}, {"status": {"status_str": "success"}}])
    backend.queue_status = AsyncMock(
        return_value={"queue_running": [], "queue_pending": []}
    )
    manager.store.create(TASK_ID, payload)
    manager.store.update(
        TASK_ID, status="failed", error_code="COMFYUI_TIMEOUT", comfy_prompt_id="saved"
    )
    await manager.retry(TASK_ID)
    await asyncio.wait_for(manager.queue.join(), timeout=3)
    assert backend.calls == [("wait", "saved")]
    assert manager.get(TASK_ID)["status"] == "completed"


@pytest.mark.parametrize("status", ["failed", "cancelled", "completed"])
def test_should_stop_polling_when_task_becomes_terminal(status):
    from types import SimpleNamespace
    from comfyui2api.generation.submission import wait_for_outputs

    async def poll(pid, *, should_stop, **kwargs):
        assert not should_stop()
        state["status"] = status
        assert should_stop()
        return []

    state = {"status": "cancelling"}
    run = SimpleNamespace(request={"output_node_id": "7"}, current=lambda: state)
    client = SimpleNamespace(wait_for_video=poll)
    asyncio.run(wait_for_outputs(run, client, "pid", kind="video", completed=0, total=1))

"""Check the committed retry state before a worker can consume it."""
import json

import pytest
from test_gateway import make_settings

from media_gateway.comfy import ComfyUIClient
from media_gateway.storage import TaskStore
from media_gateway.tasks import TaskManager, TaskStateError

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def manager(tmp_path):
    settings = make_settings(tmp_path)
    manager = TaskManager(settings, TaskStore(settings.db_path), ComfyUIClient(settings))
    manager.store.open()
    try:
        yield manager
    finally:
        await manager.stop()


def failed_job(manager, *, error="COMFYUI_TIMEOUT", **fields):
    manager.store.create("job", {
        "model": "demo", "prompt": "rewritten", "inputs_prepared": True,
        "context_ir_completed": True, "retry_count": 1, **fields,
    })
    manager.store.update("job", status="failed", error_code=error, comfy_prompt_id="upstream")


@pytest.mark.parametrize(("refresh", "source", "reset_ratio"), [
    (False, "context_ir", False),
    (True, "context_ir", True),
    (True, "image", False),
])
async def test_video_retry_keeps_source_chunks_and_only_resets_ir_derived_ratio(manager, refresh, source, reset_ratio):
    chunks = [{"input_path": "a.mp4", "output_path": "a-2k.mp4"}, {"input_path": "b.mp4", "output_path": None}]
    failed_job(
        manager, media_type="video", video_chunks=chunks,
        original_request={"content": [{"type": "image_url"}, {"type": "text", "text": "  initial  "}]},
        requested_ratio="auto", auto_ratio_source={"kind": source}, ratio="16:9", ratio_resolved=True,
    )
    await manager.retry("job", refresh_media_understanding=refresh)
    row = manager.get("job")
    saved = row["request"]
    assert row["status"] == "queued" and manager.queue.qsize() == 1
    assert saved["retry_count"] == 2 and saved["retried_at"]
    assert saved["inputs_prepared"] is True
    assert saved["refresh_media_understanding"] is refresh
    assert saved["context_ir_completed"] is (not refresh)
    assert row["prompt"] == saved["prompt"] == ("initial" if refresh else "rewritten")
    assert saved["ratio_resolved"] is (not reset_ratio)
    assert saved["ratio"] == ("auto" if reset_ratio else "16:9")
    assert saved["video_chunks"] == ([{**c, "output_path": None} for c in chunks] if refresh else chunks)
    assert row["progress"] == (0 if refresh else 47)
    assert row["comfy_prompt_id"] == (None if refresh else "upstream")
    assert saved.get("verify_comfy_prompt_id") == (None if refresh else True)


@pytest.mark.parametrize(("original", "expected"), [("  original  ", "original"), (" ", "submitted")])
async def test_image_refresh_keeps_completed_assets_and_explicit_ratio(manager, original, expected):
    failed_job(
        manager, media_type="image", n=3, original_prompt=original, verify_comfy_prompt_id=True,
        original_request={"prompt": " submitted ", "content": [{"type": "text", "text": "other"}]},
        requested_ratio="4:3", ratio="4:3", ratio_resolved=True, auto_ratio_source={"kind": "context_ir"},
    )
    output = {"assets": [{"id": "output-1", "path": "outputs/output-1.png"}]}
    manager.store.update("job", output_json=json.dumps(output))
    row = await manager.retry("job", refresh_media_understanding=True)
    assert row["prompt"] == row["request"]["prompt"] == expected
    assert row["output"] == output and row["progress"] == 33
    assert row["request"]["ratio"] == "4:3" and row["request"]["ratio_resolved"]
    assert row["comfy_prompt_id"] is None and "verify_comfy_prompt_id" not in row["request"]


@pytest.mark.parametrize("code", [
    "COMFYUI_JOB_FAILED", "COMFYUI_VALIDATION", "COMFYUI_HTTP", "COMFYUI_AUTH",
    "COMFYUI_NO_OUTPUT", "OUTPUT_DIMENSION_MISMATCH", "OUTPUT_COUNT_MISMATCH",
])
async def test_definitive_failures_discard_the_upstream_id_even_without_refresh(manager, code):
    failed_job(manager, error=code, verify_comfy_prompt_id=True)
    row = await manager.retry("job")
    assert row["comfy_prompt_id"] is None
    assert "verify_comfy_prompt_id" not in row["request"]


@pytest.mark.parametrize("status", ["queued", "running", "cancelling", "cancelled", "completed"])
async def test_retry_rejects_non_failed_tasks_without_changing_them(manager, status):
    failed_job(manager)
    before = manager.store.update("job", status=status)
    with pytest.raises(TaskStateError) as error:
        await manager.retry("job")
    assert error.value.code == "TASK_NOT_RETRYABLE"
    assert manager.get("job") == before and manager.queue.empty()


async def test_retry_treats_deleted_failures_as_missing(manager):
    assert await manager.retry("missing") is None
    failed_job(manager)
    deleted = manager.store.update("job", status="failed", deleted=1)
    assert await manager.retry("job") is None
    assert manager.get("job") == deleted and manager.queue.empty()

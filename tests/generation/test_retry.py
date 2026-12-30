from __future__ import annotations

import json

import pytest

from tests.support.assertions import wait_task
from tests.support.factories import png_data_url
from tests.support.settings import make_settings


def test_should_skip_completed_ir_when_reconnecting_to_comfyui(env):
    client, backend, llm, app = env
    backend.offline = True
    img = png_data_url(800, 600, "crimson")
    accepted = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": True,
            "prompt": "make it sunset",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [{"url": img, "name": "scene.png"}],
        },
        headers={"Idempotency-Key": "retry-after-comfy-down"},
    )
    assert accepted.status_code == 202, accepted.text
    tid = accepted.json()["id"]
    failed = wait_task(client, tid)
    assert failed["status"] == "failed", failed
    assert failed["error"]["code"] == "COMFYUI_UNAVAILABLE"
    assert failed["error"]["retryable"] is True
    assert len(llm.vision_calls) == 1
    assert len(llm.ir_calls) == 1

    # Also update the ComfyUI instance URL and bring ComfyUI back online before retrying.
    app.state.admin.upsert(
        "comfyui_instances",
        {
            "id": "inst-main",
            "name": "主 ComfyUI",
            "base_url": "http://mock-comfy-v2",
            "enabled": True,
        },
        "inst-main",
    )
    backend.offline = False
    retried = client.post(f"/v1/tasks/{tid}/retry")
    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "queued"
    assert retried.json()["version"] > failed["version"]

    completed = wait_task(client, tid)
    assert completed["status"] == "completed", completed
    # Crucial: neither media understanding nor prompt rewriting ran a second time!
    assert len(llm.vision_calls) == 1
    assert len(llm.ir_calls) == 1
    assert any(
        url.startswith("http://mock-comfy-v2/") for url in backend.requested_urls
    )
    assert completed["outputs"][0]["width"] > completed["outputs"][0]["height"]

    # Completed task cannot be retried
    conflict = client.post(f"/v1/tasks/{tid}/retry")
    assert conflict.status_code == 409


def test_should_resume_partial_batch_when_submission_receipt_is_uncertain(env):
    client, backend, llm, _ = env
    # Text-only task fails during /prompt while offline -> comfy_prompt_id was pre-saved,
    # ComfyUI never received it. Retry must verify history/queue and resubmit cleanly.
    backend.offline = True
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": True,
            "prompt": "minimal ceramic cup",
            "ratio": "1:1",
            "resolution": "1MP",
            "n": 2,
        },
        headers={"Idempotency-Key": "retry-text-partial"},
    )
    assert res.status_code == 202
    tid = res.json()["id"]
    failed = wait_task(client, tid)
    assert failed["status"] == "failed"
    assert len(llm.ir_calls) == 1

    # Reconnect, succeed on output 1, disconnect on output 2
    backend.offline = False
    backend.fail_on_submit_call = 2
    r1 = client.post(f"/v1/tasks/{tid}/retry")
    assert r1.status_code == 202
    partial = wait_task(client, tid)
    assert partial["status"] == "failed", partial
    assert len(partial["outputs"]) == 1
    assert len(llm.ir_calls) == 1

    # Reconnect and retry again -> preserves output 1 and generates only output 2
    backend.fail_on_submit_call = None
    r2 = client.post(f"/v1/tasks/{tid}/retry")
    assert r2.status_code == 202
    done = wait_task(client, tid)
    assert done["status"] == "completed", done
    assert len(done["outputs"]) == 2
    assert len(llm.ir_calls) == 1
    assert len(backend.jobs) == 2


from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.generation.manager import TaskManager, TaskStateError
from comfyui2api.persistence.tasks import TaskStore


@pytest.fixture
async def manager(tmp_path):
    settings = make_settings(tmp_path)
    manager = TaskManager(
        settings, TaskStore(settings.db_path), ComfyUIClient(settings)
    )
    manager.store.open()
    try:
        yield manager
    finally:
        await manager.stop()


def failed_job(manager, *, error="COMFYUI_TIMEOUT", **fields):
    manager.store.create(
        "job",
        {
            "model": "demo",
            "prompt": "rewritten",
            "inputs_prepared": True,
            "context_ir_completed": True,
            "retry_count": 1,
            **fields,
        },
    )
    manager.store.update(
        "job", status="failed", error_code=error, comfy_prompt_id="upstream"
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("refresh", "source", "reset_ratio"),
    [
        (False, "context_ir", False),
        (True, "context_ir", True),
        (True, "image", False),
    ],
)
async def test_should_reset_only_ir_ratio_when_retrying_chunked_video(
    manager, refresh, source, reset_ratio
):
    chunks = [
        {"input_path": "a.mp4", "output_path": "a-2k.mp4"},
        {"input_path": "b.mp4", "output_path": None},
    ]
    failed_job(
        manager,
        media_type="video",
        video_chunks=chunks,
        original_request={
            "content": [{"type": "image_url"}, {"type": "text", "text": "  initial  "}]
        },
        requested_ratio="auto",
        auto_ratio_source={"kind": source},
        ratio="16:9",
        ratio_resolved=True,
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
    assert saved["video_chunks"] == (
        [{**c, "output_path": None} for c in chunks] if refresh else chunks
    )
    assert row["progress"] == (0 if refresh else 47)
    assert row["comfy_prompt_id"] == (None if refresh else "upstream")
    assert saved.get("verify_comfy_prompt_id") == (None if refresh else True)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("original", "expected"), [("  original  ", "original"), (" ", "submitted")]
)
async def test_should_preserve_assets_and_ratio_when_refreshing_image_understanding(
    manager, original, expected
):
    failed_job(
        manager,
        media_type="image",
        n=3,
        original_prompt=original,
        verify_comfy_prompt_id=True,
        original_request={
            "prompt": " submitted ",
            "content": [{"type": "text", "text": "other"}],
        },
        requested_ratio="4:3",
        ratio="4:3",
        ratio_resolved=True,
        auto_ratio_source={"kind": "context_ir"},
    )
    output = {"assets": [{"id": "output-1", "path": "outputs/output-1.png"}]}
    manager.store.update("job", output_json=json.dumps(output))
    row = await manager.retry("job", refresh_media_understanding=True)
    assert row["prompt"] == row["request"]["prompt"] == expected
    assert row["output"] == output and row["progress"] == 33
    assert row["request"]["ratio"] == "4:3" and row["request"]["ratio_resolved"]
    assert (
        row["comfy_prompt_id"] is None
        and "verify_comfy_prompt_id" not in row["request"]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "code",
    [
        "COMFYUI_JOB_FAILED",
        "COMFYUI_VALIDATION",
        "COMFYUI_NO_OUTPUT",
        "OUTPUT_DIMENSION_MISMATCH",
        "OUTPUT_COUNT_MISMATCH",
    ],
)
async def test_should_discard_prompt_id_when_execution_failure_is_definitive(
    manager, code
):
    failed_job(manager, error=code, verify_comfy_prompt_id=True)
    row = await manager.retry("job")
    assert row["comfy_prompt_id"] is None
    assert "verify_comfy_prompt_id" not in row["request"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status", ["queued", "running", "cancelling", "cancelled", "completed"]
)
async def test_should_preserve_state_when_retrying_non_failed_task(manager, status):
    failed_job(manager)
    before = manager.store.update("job", status=status)
    with pytest.raises(TaskStateError) as error:
        await manager.retry("job")
    assert error.value.code == "TASK_NOT_RETRYABLE"
    assert manager.get("job") == before and manager.queue.empty()


@pytest.mark.anyio
async def test_should_report_missing_when_failed_task_was_deleted(manager):
    assert await manager.retry("missing") is None
    failed_job(manager)
    deleted = manager.store.update("job", status="failed", deleted=1)
    assert await manager.retry("job") is None
    assert manager.get("job") == deleted and manager.queue.empty()


@pytest.mark.anyio
@pytest.mark.parametrize("code", ["COMFYUI_HTTP", "COMFYUI_AUTH"])
async def test_should_verify_prompt_when_http_failure_follows_acceptance(manager, code):
    failed_job(manager, error=code)
    row = await manager.retry("job")
    assert row["comfy_prompt_id"] == "upstream"
    assert row["request"]["verify_comfy_prompt_id"]


@pytest.mark.parametrize("move", [True, False])
def test_should_avoid_duplicate_execution_when_first_download_fails(
    service, monkeypatch, move
):
    import httpx

    from tests.support.factories import body

    client, backend, app = service
    original = type(backend).__call__
    downloads = []

    async def flaky(self, request):
        if request.url.path == "/view":
            downloads.append(request.url.host)
            if len(downloads) == 1:
                return httpx.Response(503)
        return await original(self, request)

    monkeypatch.setattr(type(backend), "__call__", flaky)
    result = client.post(
        "/v1/images/generations",
        json=body(),
        headers={"Idempotency-Key": "download-once"},
    )
    tid = result.json()["id"]
    assert wait_task(client, tid)["error"]["code"] == "COMFYUI_HTTP"
    before = app.state.manager.get(tid)
    instance = before["request"]["comfyui_instance_id"]
    if move:
        app.state.admin.upsert(
            "comfyui_instances", {"base_url": "https://moved.invalid"}, instance
        )
    retried = client.post("/v1/tasks/" + tid + "/retry")
    if move:
        assert retried.status_code == 409
        assert app.state.manager.get(tid) == before
        assert downloads == ["mock-comfy"]
    else:
        assert retried.status_code == 202
        assert wait_task(client, tid)["status"] == "completed"
        assert len(downloads) == 2
    assert len(backend.jobs) == 1

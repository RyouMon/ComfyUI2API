"""Exercise the real worker and SQLite checkpoints with controlled ComfyUI results."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from PIL import Image
from test_auto_ratio_retry_cache import DynamicComfyBackend, png_data_url
from test_gateway import PNG_BYTES, make_settings

from media_gateway.comfy import ComfyOutput, ComfyUIClient
from media_gateway.models import VideoRequest, normalize_video_request
from media_gateway.storage import TaskStore
from media_gateway.tasks import TaskManager

TASK_ID = "tsk_outputs"
PNG = ComfyOutput("result.png", "", "output", "image/png", PNG_BYTES)
MAX_SEED = 2**53 - 1


def image_request(**overrides):
    return {
        "media_type": "image", "model": "fixture", "prompt": "blue vase",
        "seed": MAX_SEED, "width": 64, "height": 64, "output_node_id": "2",
        "workflow_api_json": {
            "1": {"class_type": "MiniMaxH3ImageConditioning",
                  "inputs": {"prompt": "", "seed": 0, "images.image_0": None}},
            "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
        },
        "workflow_input_bindings": [
            {"key": key, "node_id": "1", "field": field}
            for key, field in (("prompt", "prompt"), ("seed", "seed"), ("images", "images.image_0"))
        ],
        **overrides,
    }


@asynccontextmanager
async def worker(tmp_path, *results):
    settings = make_settings(tmp_path)
    backend = DynamicComfyBackend()
    client = ComfyUIClient(settings, transport=httpx.MockTransport(backend))
    manager = TaskManager(settings, TaskStore(settings.db_path), client)
    progress = []
    replies = iter(results)

    async def receive(prompt_id, *, progress_callback, **kwargs):
        assert prompt_id in backend.jobs
        for value in (60, 25, 105):
            await progress_callback(value)
            progress.append(manager.get(TASK_ID)["progress"])
        return next(replies)

    client.wait_for_video = receive
    await manager.start()
    try:
        yield manager, backend, progress
    finally:
        await manager.stop()


async def run_task(manager, request):
    await manager.create(request, task_id=TASK_ID)
    await asyncio.wait_for(manager.queue.join(), timeout=5)
    return manager.get(TASK_ID)


def test_batch_reuses_upload_and_maps_noisy_progress_and_wrapping_seeds(tmp_path):
    async def run():
        async with worker(tmp_path, [PNG], [PNG]) as (manager, backend, progress):
            request = image_request(n=2, images=[png_data_url(64, 64)], output_format="jpeg")
            row = await run_task(manager, request)
            assert row["status"] == "completed", row["error_message"]
            assert progress == [30, 30, 49, 80, 80, 99]
            assert row["progress"] == 100
            assert backend.upload_calls == 1
            graphs = list(backend.jobs.values())
            assert [g["1"]["inputs"]["seed"] for g in graphs] == [MAX_SEED, 0]
            assert all(g["gateway_image_1"]["inputs"]["image"] == "test/ref-1.png" for g in graphs)
            assets = row["output"]["assets"]
            assert [(a["id"], a["seed"]) for a in assets] == [("output-1", MAX_SEED), ("output-2", 0)]
            for asset in assets:
                path = manager.settings.task_dir(TASK_ID) / asset["path"]
                assert path.suffix == ".jpeg" and asset["mime_type"] == "image/jpeg"
                assert asset["size_bytes"] == path.stat().st_size
                with Image.open(path) as image:
                    assert (image.format, image.size) == ("JPEG", (64, 64))

    asyncio.run(run())


def test_retry_preserves_first_asset_and_resumes_at_failed_iteration(tmp_path):
    async def run():
        async with worker(tmp_path, [PNG], [PNG, PNG], [PNG], [PNG]) as (manager, backend, _):
            failed = await run_task(manager, image_request(n=3))
            assert (failed["status"], failed["error_code"]) == ("failed", "OUTPUT_COUNT_MISMATCH")
            first, = failed["output"]["assets"]
            folder = manager.settings.task_dir(TASK_ID)
            assert [p.name for p in (folder / "outputs").iterdir()] == ["output-1.png"]
            retried = await manager.retry(TASK_ID)
            assert retried["progress"] == 33
            await asyncio.wait_for(manager.queue.join(), timeout=5)
            completed = manager.get(TASK_ID)
            assert completed["status"] == "completed", completed["error_message"]
            assert completed["error_code"] is None
            assert [g["1"]["inputs"]["seed"] for g in backend.jobs.values()] == [MAX_SEED, 0, 0, 1]
            assets = completed["output"]["assets"]
            assert assets[0] == first
            assert [a["path"] for a in assets] == [f"outputs/output-{i}.png" for i in (1, 2, 3)]
            assert all((folder / a["path"]).read_bytes() == PNG_BYTES for a in assets)

    asyncio.run(run())


@pytest.mark.parametrize(("outputs", "code"), [
    ([], "COMFYUI_NO_OUTPUT"),
    ([PNG, PNG], "OUTPUT_COUNT_MISMATCH"),
    ([PNG], "OUTPUT_DIMENSION_MISMATCH"),
])
def test_invalid_image_result_fails_without_publishing_an_asset(tmp_path, outputs, code):
    async def run():
        async with worker(tmp_path, outputs) as (manager, _, progress):
            row = await run_task(manager, image_request(width=128))
            assert (row["status"], row["error_code"]) == ("failed", code)
            assert progress == [60, 60, 99]
            assert row["output"] is None
            assert not list((manager.settings.task_dir(TASK_ID) / "outputs").glob("*"))

    asyncio.run(run())


def test_video_keeps_first_output_and_falls_back_to_input_duration_when_probe_fails(tmp_path):
    async def run():
        video = ComfyOutput("movie.webm", "", "output", "video/webm", b"unprobeable")
        async with worker(tmp_path, [video, PNG]) as (manager, _, _):
            request = normalize_video_request(
                VideoRequest(prompt="a blue vase", duration=1, mode="reference", images=[png_data_url(64, 64)]),
                manager.settings,
            )
            request["input_video_duration"] = 1.25
            row = await run_task(manager, request)
            assert row["status"] == "completed", row["error_message"]
            asset, = row["output"]["assets"]
            assert (asset["mime_type"], asset["duration"]) == ("video/webm", 1.25)
            assert asset["path"] == "outputs/output-1.webm"
            assert Path(row["video_path"]).read_bytes() == video.data

    asyncio.run(run())

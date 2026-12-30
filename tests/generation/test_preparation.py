from __future__ import annotations

import asyncio

import httpx
import pytest
from PIL import Image

from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.clients.llm import LLMError
from comfyui2api.generation.manager import TaskManager
from comfyui2api.persistence.tasks import TaskStore
from tests.support.fakes.comfyui import ImageBackend
from tests.support.settings import make_settings


@pytest.fixture
async def manager(tmp_path):
    settings = make_settings(tmp_path)
    settings.ensure_directories()
    backend = ImageBackend()
    backend.jobs["existing"] = {}
    client = ComfyUIClient(settings, transport=httpx.MockTransport(backend))
    manager = TaskManager(settings, TaskStore(settings.db_path), client)
    # Drive one task at a time so the cancellation boundary is deterministic.
    manager.store.open()
    try:
        yield manager
    finally:
        await manager.stop()


def request(**fields):
    return dict(model="demo", prompt="a vase", context_ir_enabled=True, **fields)


@pytest.mark.anyio
@pytest.mark.parametrize("prepared", [False, True])
async def test_should_checkpoint_ratio_when_ir_configuration_is_missing(
    manager, prepared
):
    folder = manager.settings.task_dir("job")
    Image.new("RGB", (160, 90)).save(folder / "frame.png")
    images = [{"type": "file", "path": "frame.png"}]
    if prepared:
        # A prepared request only needs the primary image to resolve its ratio.
        images.append({"type": "file", "path": "archived.png"})
    manager.store.create(
        "job",
        request(
            media_type="image",
            images=images,
            inputs_prepared=prepared,
            requested_ratio="auto",
            ratio="auto",
            resolution="1MP",
        ),
    )

    with pytest.raises(LLMError) as error:
        await manager._process("job")
    assert error.value.code == "IR_CONFIG_MISSING"
    saved = manager.get("job")["request"]
    assert saved["inputs_prepared"] and saved["ratio_resolved"]
    assert saved["ratio"] == "16:9"
    assert saved["auto_ratio_source"]["kind"] == "image"
    if not prepared:
        assert (folder / saved["images"][0]["path"]).parent == folder / "inputs"


@pytest.mark.anyio
@pytest.mark.parametrize("user_cancel", [True, False])
async def test_should_distinguish_user_stop_from_shutdown_when_ir_is_interrupted(
    manager, monkeypatch, user_cancel
):
    started = asyncio.Event()
    interrupted = asyncio.Event()
    kind = "image" if user_cancel else "video"

    async def blocked_ir(*, progress, **kwargs):
        await progress({"status": "complete"})
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    runner = "run_image_ir" if kind == "image" else "run_context_ir"
    monkeypatch.setattr("comfyui2api.generation.manager." + runner, blocked_ir)
    manager.store.create(
        "job",
        request(
            media_type=kind, inputs_prepared=True, ir_model_snapshot={"id": "demo"}
        ),
    )
    processing = asyncio.create_task(manager._process("job"))
    try:
        await asyncio.wait_for(started.wait(), 3)
        assert manager.get("job")["stage"] == "writing_prompt"
        if user_cancel:
            await manager.cancel("job")
            await asyncio.wait_for(processing, 3)
            assert manager.get("job")["status"] == "cancelled"
            assert manager.store.recover_in_progress() == []
        else:
            processing.cancel()
            with pytest.raises(asyncio.CancelledError):
                await processing
            assert manager.store.recover_in_progress() == ["job"]
        assert interrupted.is_set()
        assert not (manager.settings.task_dir("job") / "context_ir.json").exists()
    finally:
        processing.cancel()
        await asyncio.gather(processing, return_exceptions=True)


@pytest.mark.anyio
async def test_should_resume_polling_when_existing_prompt_lacks_local_inputs(manager):
    manager.store.create(
        "job",
        request(
            media_type="image",
            images=[{"type": "file", "path": "missing.png"}],
            requested_ratio="auto",
            width=64,
            height=64,
            seed=5,
            output_node_id="2",
        ),
    )
    manager.store.update("job", status="running", comfy_prompt_id="existing")
    assert manager.store.recover_in_progress() == ["job"]

    await manager._process("job")
    row = manager.get("job")
    assert row["status"] == "completed"
    assert row["comfy_prompt_id"] == "existing"
    assert (
        manager.settings.task_dir("job") / row["output"]["assets"][0]["path"]
    ).is_file()

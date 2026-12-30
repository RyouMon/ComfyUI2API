from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from tests.support.assertions import wait_task
from tests.support.factories import png_data_url


def test_should_invalidate_cached_results_when_refreshing_media(env):
    client, _, llm, _ = env
    llm.vision_description_seq = [
        "初始观察：穿蓝色外套的角色。",
        "刷新后的新观察：穿深蓝色牛仔外套的角色。",
        "第二张全新素材的观察：咖啡馆木桌。",
    ]
    same_img = png_data_url(512, 512, "navy")
    other_img = png_data_url(512, 512, "saddlebrown")

    # Task 1: first time seeing same_img -> cache miss, 1 vision call
    t1 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "edit 1",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": same_img, "name": "hero.png"}],
            },
            headers={"Idempotency-Key": "cache-1"},
        ).json()["id"],
    )
    assert t1["status"] == "completed", t1
    assert len(llm.vision_calls) == 1
    d1 = client.get(f"/v1/tasks/{t1['id']}/details").json()
    assert d1["context_ir"]["media_observations"][0]["cached"] is False
    assert (
        d1["context_ir"]["media_observations"][0]["summary"]
        == "初始观察：穿蓝色外套的角色。"
    )

    # Task 2: same image reused -> cache hit, STILL 1 vision call!
    t2 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "edit 2 with different prompt",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": same_img, "name": "hero-renamed.png"}],
            },
            headers={"Idempotency-Key": "cache-2"},
        ).json()["id"],
    )
    assert t2["status"] == "completed", t2
    assert len(llm.vision_calls) == 1
    d2 = client.get(f"/v1/tasks/{t2['id']}/details").json()
    assert d2["context_ir"]["media_observations"][0]["cached"] is True
    assert (
        d2["context_ir"]["media_observations"][0]["summary"]
        == "初始观察：穿蓝色外套的角色。"
    )

    # Task 3: refresh_media_understanding=True -> forces fresh vision call and updates cache!
    t3 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "edit 3 refresh",
                "ratio": "auto",
                "resolution": "1MP",
                "refresh_media_understanding": True,
                "images": [{"url": same_img, "name": "hero.png"}],
            },
            headers={"Idempotency-Key": "cache-3-refresh"},
        ).json()["id"],
    )
    assert t3["status"] == "completed", t3
    assert len(llm.vision_calls) == 2
    d3 = client.get(f"/v1/tasks/{t3['id']}/details").json()
    assert d3["context_ir"]["media_observations"][0]["cached"] is False
    assert (
        d3["context_ir"]["media_observations"][0]["summary"]
        == "刷新后的新观察：穿深蓝色牛仔外套的角色。"
    )

    # Task 4: same_img + brand new other_img without refresh -> same_img hits updated cache, other_img calls vision once!
    t4 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "combine hero with table",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [
                    {"url": same_img, "name": "hero.png"},
                    {"url": other_img, "name": "table.png"},
                ],
            },
            headers={"Idempotency-Key": "cache-4-mixed"},
        ).json()["id"],
    )
    assert t4["status"] == "completed", t4
    assert len(llm.vision_calls) == 3
    d4 = client.get(f"/v1/tasks/{t4['id']}/details").json()
    assert d4["context_ir"]["media_observations"][0]["cached"] is True
    assert (
        d4["context_ir"]["media_observations"][0]["summary"]
        == "刷新后的新观察：穿深蓝色牛仔外套的角色。"
    )
    assert d4["context_ir"]["media_observations"][1]["cached"] is False
    assert (
        d4["context_ir"]["media_observations"][1]["summary"]
        == "第二张全新素材的观察：咖啡馆木桌。"
    )


def test_should_reuse_first_asset_when_retrying_partial_failure_without_refresh(env):
    client, backend, llm, _ = env
    img1 = png_data_url(512, 512, "gold")
    img2 = png_data_url(512, 512, "orchid")
    llm.fail_vision_on = 2

    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "prompt": "merge both",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [
                {"url": img1, "name": "one.png"},
                {"url": img2, "name": "two.png"},
            ],
        },
        headers={"Idempotency-Key": "mid-understanding-fail"},
    )
    assert res.status_code == 202
    tid = res.json()["id"]
    failed = wait_task(client, tid)
    assert failed["status"] == "failed"
    assert len(llm.vision_calls) == 2

    # Fix vision LLM and trigger default breakpoint retry: img1 hits cache, only img2 calls vision!
    llm.fail_vision_on = None
    backend.offline = True
    assert client.post(f"/v1/tasks/{tid}/retry").status_code == 202
    failed_comfy = wait_task(client, tid)
    assert failed_comfy["status"] == "failed"
    assert failed_comfy["error"]["code"] == "COMFYUI_UNAVAILABLE"
    assert len(llm.vision_calls) == 3  # Only img2 was analyzed (img1 hit cache)!
    assert len(llm.ir_calls) == 1

    # Now retry with explicit refresh_media_understanding=True -> re-understands BOTH images & rewrites prompt!
    backend.offline = False
    assert (
        client.post(
            f"/v1/tasks/{tid}/retry", json={"refresh_media_understanding": True}
        ).status_code
        == 202
    )
    done = wait_task(client, tid)
    assert done["status"] == "completed", done
    assert len(llm.vision_calls) == 5  # Both img1 and img2 re-understood
    assert len(llm.ir_calls) == 2


def test_should_isolate_cached_results_when_vision_model_changes(env):
    client, _, llm, _ = env
    img = png_data_url(512, 512, "coral")

    # Run with default vision-v1
    t1 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir:ir:prov-vision",
                "prompt": "edit v1",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": img, "name": "same.png"}],
            },
            headers={"Idempotency-Key": "cache-model-v1"},
        ).json()["id"],
    )
    assert t1["status"] == "completed", t1
    assert len(llm.vision_calls) == 1

    # Discover the vision-v2 model variant from /v1/models
    models = client.get("/v1/models?type=image").json()["data"]
    v2_model = next(
        m["id"]
        for m in models
        if m["base_model_id"] == "img-edit-ir"
        and m["context_ir"]["llm_model"] == "vision-v2"
    )

    t2 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": v2_model,
                "prompt": "edit v2",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": img, "name": "same.png"}],
            },
            headers={"Idempotency-Key": "cache-model-v2"},
        ).json()["id"],
    )
    assert t2["status"] == "completed", t2
    assert len(llm.vision_calls) == 2


import shutil
import subprocess

from comfyui2api.core.config import Settings
from comfyui2api.prompting.understanding import (
    MediaUnderstanding,
    UnderstandingError,
    frame_times,
)


class StubAdmin:
    def __init__(self) -> None:
        self.providers = {
            "vision": {
                "id": "vision",
                "enabled": 1,
                "kind": "local",
                "base_url": "http://mock/v1",
                "model": "vision-model",
                "models": [
                    {
                        "model": "vision-model",
                        "name": "Vision",
                        "max_tokens": 8192,
                        "context_length": 32768,
                    },
                    {
                        "model": "vision-large",
                        "name": "Vision Large",
                        "max_tokens": 12288,
                        "context_length": 65536,
                    },
                ],
                "config_json": {"source": "localai"},
            },
            "asr": {
                "id": "asr",
                "enabled": 1,
                "kind": "local",
                "base_url": "http://mock/v1",
                "model": "asr-model",
                "config_json": {"source": "localai"},
            },
        }

    def get_with_secrets(self, table: str, item_id: str):
        return self.providers.get(item_id)


class FakeVisionClient:
    def __init__(self, fail_on: int | None = None) -> None:
        self.calls: list[list[dict]] = []
        self.max_tokens: list[int | None] = []
        self.providers: list[dict] = []
        self.fail_on = fail_on

    async def complete(
        self, provider, messages, *, max_tokens=None, response_format=None
    ):
        self.calls.append(messages)
        self.max_tokens.append(max_tokens)
        self.providers.append(provider)
        if self.fail_on is not None and len(self.calls) == self.fail_on:
            raise UnderstandingError("模拟视觉模型失败", "MEDIA_VISION_FAILED")
        return json.dumps(
            {"description": "已读取该预处理素材的可见内容。", "uncertainties": []},
            ensure_ascii=False,
        )


class ObservingUnderstanding(MediaUnderstanding):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.transcriptions: list[str] = []

    async def transcribe(self, path: Path) -> str:
        self.transcriptions.append(path.name)
        return "测试音频转写"


def make_settings(tmp_path: Path) -> Settings:
    data = tmp_path / "data"
    return Settings(
        service_name="Media Understanding Test",
        gateway_token="",
        comfyui_base_url="http://mock-comfy",
        comfyui_bearer_token="",
        data_dir=data,
        db_path=data / "tasks.sqlite3",
        workflow_template_path=tmp_path / "workflow.json",
        comfyui_timeout_seconds=10.0,
        task_timeout_seconds=60.0,
        poll_seconds=0.5,
        worker_count=1,
        output_node_id="7",
        default_model="minimaxh3",
        default_acceleration="h3-larry6",
        max_media_bytes=32 * 1024 * 1024,
        localai_base_url="http://mock-localai/v1",
        localai_api_key="",
        localai_model="mock-local-model",
        spark_base_url="http://mock-spark/v1",
        spark_api_key="",
        spark_model="mock-spark-model",
        frontend_dir=tmp_path / "frontend",
        media_vision_provider_id="vision",
        media_asr_provider_id="asr",
        media_video_interval_seconds=2.0,
        media_max_duration_seconds=300.0,
    )


def run_ffmpeg(*args: str) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is required for media understanding integration tests")
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", *args], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def write_inputs(task_dir: Path) -> None:
    input_dir = task_dir / "inputs"
    input_dir.mkdir(parents=True)
    Image.new("RGB", (64, 48), "#d84a4a").save(input_dir / "image-00.jpg")
    run_ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "color=c=blue:s=96x64:r=5:d=5",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=5",
        "-shortest",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(input_dir / "video-00.mp4"),
    )
    run_ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=660:duration=3",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(input_dir / "audio-00.wav"),
    )


def references() -> dict:
    return {
        "mode": "reference",
        "images": [
            {"type": "file", "path": "inputs/image-00.jpg", "name": "image-00.jpg"}
        ],
        "videos": [
            {"type": "file", "path": "inputs/video-00.mp4", "name": "video-00.mp4"}
        ],
        "audios": [
            {"type": "file", "path": "inputs/audio-00.wav", "name": "audio-00.wav"}
        ],
    }


def test_should_sample_start_and_tail_when_planning_video_frames() -> None:
    values = frame_times(5.0, 2.0)
    assert values[0] == 0
    assert values[-1] >= 4.8
    assert len(values) >= 3


def test_should_use_ir_provider_when_vision_provider_is_unspecified() -> None:
    settings = make_settings(Path("/tmp/media-understanding-provider-test"))
    analyzer = MediaUnderstanding(
        settings,
        StubAdmin(),
        {"ir_provider_id": "asr", "config_json": {}},
    )
    assert analyzer.vision_id == "asr"


@pytest.mark.anyio
async def test_should_use_selected_model_when_analyzing_visual_input(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    source = tmp_path / "reference.jpg"
    Image.new("RGB", (32, 32), "red").save(source)
    client = FakeVisionClient()
    analyzer = MediaUnderstanding(
        settings,
        StubAdmin(),
        {"ir_provider_id": "vision", "ir_model": "vision-large", "config_json": {}},
        client=client,
    )

    result = await analyzer.visual(source, "描述图片")

    assert result["model"] == "vision-large"
    assert client.providers[0]["model"] == "vision-large"
    assert client.max_tokens == [None]


@pytest.mark.anyio
async def test_should_skip_audio_when_processing_mixed_media(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    task_dir = settings.task_dir("task-all-media")
    write_inputs(task_dir)
    client = FakeVisionClient()
    analyzer = ObservingUnderstanding(
        settings,
        StubAdmin(),
        {"config_json": {"media_understanding": {}}},
        client=client,
    )

    report = await analyzer.analyze(references(), task_dir)

    assert report["status"] == "complete"
    assert report["total"] == 3
    assert report["completed"] == 3
    assert len(report["assets"]) == 3
    assert len(client.calls) >= 2
    assert client.max_tokens and all(value is None for value in client.max_tokens)
    assert all(provider["model"] == "vision-model" for provider in client.providers)
    assert analyzer.transcriptions == []  # Audio understanding is explicitly disabled.
    assert (task_dir / "understanding" / "manifest.json").is_file()

    image_asset, video_asset, audio_asset = report["assets"]
    assert audio_asset["status"] == "skipped"
    assert video_asset["audio"]["status"] == "skipped"
    assert audio_asset["audio"]["status"] == "skipped"
    assert image_asset["visual"]["description"]
    assert video_asset["sampling"]["sampled_not_every_frame"] is True
    assert video_asset["visual_pages"]
    for asset in report["assets"]:
        for artifact in asset["artifacts"]:
            assert (task_dir / artifact).is_file(), artifact


@pytest.mark.anyio
async def test_should_record_failure_and_stop_when_asset_analysis_fails(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    task_dir = settings.task_dir("task-failure")
    input_dir = task_dir / "inputs"
    input_dir.mkdir(parents=True)
    Image.new("RGB", (32, 32), "red").save(input_dir / "image-00.jpg")
    Image.new("RGB", (32, 32), "green").save(input_dir / "image-01.jpg")
    normalized = {
        "mode": "reference",
        "images": [
            {"type": "file", "path": "inputs/image-00.jpg", "name": "first.jpg"},
            {"type": "file", "path": "inputs/image-01.jpg", "name": "second.jpg"},
        ],
        "videos": [],
        "audios": [],
    }
    analyzer = ObservingUnderstanding(
        settings,
        StubAdmin(),
        {"config_json": {"media_understanding": {}}},
        client=FakeVisionClient(fail_on=2),
    )

    with pytest.raises(UnderstandingError):
        await analyzer.analyze(normalized, task_dir)

    manifest = json.loads(
        (task_dir / "understanding" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["status"] == "failed"
    assert manifest["completed"] == 1
    assert len(manifest["assets"]) == 1

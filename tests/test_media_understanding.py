from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from media_gateway.config import Settings
from media_gateway.media_understanding import MediaUnderstanding, UnderstandingError, frame_times


@pytest.fixture
def anyio_backend():
    return "asyncio"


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
                    {"model": "vision-model", "name": "Vision", "max_tokens": 8192, "context_length": 32768},
                    {"model": "vision-large", "name": "Vision Large", "max_tokens": 12288, "context_length": 65536},
                ],
                "config_json": {"source": "localai"},
            },
            "asr": {"id": "asr", "enabled": 1, "kind": "local", "base_url": "http://mock/v1", "model": "asr-model", "config_json": {"source": "localai"}},
        }

    def get_with_secrets(self, table: str, item_id: str):
        return self.providers.get(item_id)


class FakeVisionClient:
    def __init__(self, fail_on: int | None = None) -> None:
        self.calls: list[list[dict]] = []
        self.max_tokens: list[int | None] = []
        self.providers: list[dict] = []
        self.fail_on = fail_on

    async def complete(self, provider, messages, *, max_tokens=None, response_format=None):
        self.calls.append(messages)
        self.max_tokens.append(max_tokens)
        self.providers.append(provider)
        if self.fail_on is not None and len(self.calls) == self.fail_on:
            raise UnderstandingError("模拟视觉模型失败", "MEDIA_VISION_FAILED")
        return json.dumps({"description": "已读取该预处理素材的可见内容。", "uncertainties": []}, ensure_ascii=False)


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
    result = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def write_inputs(task_dir: Path) -> None:
    input_dir = task_dir / "inputs"
    input_dir.mkdir(parents=True)
    Image.new("RGB", (64, 48), "#d84a4a").save(input_dir / "image-00.jpg")
    run_ffmpeg(
        "-f", "lavfi", "-i", "color=c=blue:s=96x64:r=5:d=5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
        "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(input_dir / "video-00.mp4"),
    )
    run_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=660:duration=3",
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(input_dir / "audio-00.wav"),
    )


def references() -> dict:
    return {
        "mode": "reference",
        "images": [{"type": "file", "path": "inputs/image-00.jpg", "name": "image-00.jpg"}],
        "videos": [{"type": "file", "path": "inputs/video-00.mp4", "name": "video-00.mp4"}],
        "audios": [{"type": "file", "path": "inputs/audio-00.wav", "name": "audio-00.wav"}],
    }


def test_frame_times_cover_start_and_tail() -> None:
    values = frame_times(5.0, 2.0)
    assert values[0] == 0
    assert values[-1] >= 4.8
    assert len(values) >= 3


def test_selected_ir_provider_is_the_default_vision_provider() -> None:
    settings = make_settings(Path("/tmp/media-understanding-provider-test"))
    analyzer = MediaUnderstanding(
        settings,
        StubAdmin(),
        {"ir_provider_id": "asr", "config_json": {}},
    )
    assert analyzer.vision_id == "asr"


@pytest.mark.anyio
async def test_selected_ir_model_is_used_for_visual_understanding(tmp_path: Path) -> None:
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
async def test_understanding_reads_images_and_video_but_skips_audio(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    task_dir = settings.task_dir("task-all-media")
    write_inputs(task_dir)
    client = FakeVisionClient()
    analyzer = ObservingUnderstanding(settings, StubAdmin(), {"config_json": {"media_understanding": {}}}, client=client)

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
async def test_failed_asset_writes_failed_manifest_and_stops(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    task_dir = settings.task_dir("task-failure")
    input_dir = task_dir / "inputs"
    input_dir.mkdir(parents=True)
    Image.new("RGB", (32, 32), "red").save(input_dir / "image-00.jpg")
    Image.new("RGB", (32, 32), "green").save(input_dir / "image-01.jpg")
    normalized = {"mode": "reference", "images": [
        {"type": "file", "path": "inputs/image-00.jpg", "name": "first.jpg"},
        {"type": "file", "path": "inputs/image-01.jpg", "name": "second.jpg"},
    ], "videos": [], "audios": []}
    analyzer = ObservingUnderstanding(
        settings,
        StubAdmin(),
        {"config_json": {"media_understanding": {}}},
        client=FakeVisionClient(fail_on=2),
    )

    with pytest.raises(UnderstandingError):
        await analyzer.analyze(normalized, task_dir)

    manifest = json.loads((task_dir / "understanding" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    assert manifest["completed"] == 1
    assert len(manifest["assets"]) == 1

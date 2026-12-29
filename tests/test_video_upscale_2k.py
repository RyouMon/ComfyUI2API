from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from media_gateway.main import create_app
from media_gateway.model_presets import open_h3_regenerate_2k_preset
from media_gateway.video_preprocess import plan_video_chunks
from media_gateway.workflow import resolve_dimensions
from test_gateway import make_settings


def fake_mp4_data_url(payload: bytes = b"\x00\x00\x00\x18ftypmp42fake-video-bytes") -> str:
    return "data:video/mp4;base64," + base64.b64encode(payload).decode("ascii")


class UpscaleComfyBackend:
    def __init__(self) -> None:
        self.uploads: list[dict[str, str]] = []
        self.jobs: dict[str, dict] = {}
        self.submit_calls = 0
        self.fail_on_submit_call: int | None = None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {}, "devices": []}, request=request)
        if path == "/upload/image":
            content = request.content.decode("latin-1", errors="ignore")
            filename = "video.mp4"
            if 'filename="' in content:
                filename = content.split('filename="', 1)[1].split('"', 1)[0]
            subfolder = "comfyui2api/test"
            if 'name="subfolder"' in content:
                part = content.split('name="subfolder"', 1)[1].split("\r\n\r\n", 1)[1]
                subfolder = part.split("\r\n", 1)[0].strip()
            self.uploads.append({"name": filename, "subfolder": subfolder})
            return httpx.Response(
                200,
                json={"name": filename, "subfolder": subfolder, "type": "input"},
                request=request,
            )
        if path == "/prompt":
            self.submit_calls += 1
            if self.fail_on_submit_call == self.submit_calls:
                raise httpx.ConnectError("ComfyUI temporary disconnect", request=request)
            data = json.loads(request.content)
            pid = data["prompt_id"]
            self.jobs[pid] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": pid}, request=request)
        if path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []}, request=request)
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            graph = self.jobs.get(pid)
            if not graph:
                return httpx.Response(200, json={}, request=request)
            output_node = "42" if "42" in graph else "7"
            return httpx.Response(
                200,
                json={
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {
                            output_node: {
                                "videos": [{"filename": f"{pid}.mp4", "subfolder": "", "type": "output"}]
                            }
                        },
                    }
                },
                request=request,
            )
        if path == "/view":
            return httpx.Response(
                200,
                content=b"\x00\x00\x00\x18ftypmp42upscaled-2k-bytes",
                headers={"content-type": "video/mp4"},
                request=request,
            )
        if path.startswith("/object_info/"):
            return httpx.Response(200, json={}, request=request)
        return httpx.Response(404, request=request)


def wait_task(client: TestClient, task_id: str) -> dict:
    last = None
    for _ in range(150):
        resp = client.get(f"/v1/tasks/{task_id}")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in ("completed", "failed", "cancelled"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"Task did not finish in time: {last}")


@pytest.fixture
def upscale_env(tmp_path: Path):
    backend = UpscaleComfyBackend()
    app = create_app(make_settings(tmp_path), httpx.MockTransport(backend))
    with TestClient(app) as client:
        admin = app.state.admin
        instances = admin.list_comfyui_instances()
        instance_id = instances[0]["id"]
        preset = open_h3_regenerate_2k_preset()["model"]
        preset["comfyui_instance_id"] = instance_id
        preset["ir_use_all"] = True
        admin.upsert("video_models", preset)
        yield client, backend, app


def test_2k_resolution_dimensions_and_default_model_isolation(upscale_env):
    client, _, _ = upscale_env
    assert resolve_dimensions("2K", "16:9") == ("2K", "16:9", 2560, 1440)
    assert resolve_dimensions("2K", "9:16") == ("2K", "9:16", 1440, 2560)
    assert resolve_dimensions("2K", "3:4") == ("2K", "3:4", 1664, 2208)

    # Regular H3 model must NOT expose 2K by default.
    regular = client.get("/v1/models/minimaxh3").json()
    assert "2K" not in regular["capabilities"]["resolutions"]
    assert regular["capabilities"]["max_reference_images"] == 9
    assert regular["capabilities"]["max_reference_videos"] == 3

    # Dedicated upscale model exposes 2K, auto ratio default, and single-video reference limit.
    upscale = client.get("/v1/models/minimax-h3-upscale-2k").json()
    assert "2K" in upscale["capabilities"]["resolutions"]
    assert upscale["capabilities"]["defaults"]["resolution"] == "2K"
    assert upscale["capabilities"]["defaults"]["ratio"] == "auto"
    assert upscale["capabilities"]["modes"] == ["reference"]
    assert upscale["capabilities"]["max_reference_images"] == 0
    assert upscale["capabilities"]["max_reference_videos"] == 1
    assert upscale["capabilities"]["max_reference_audios"] == 0
    assert set(upscale["parameters_schema"]["properties"]) == {"steps", "sharp_curve", "strength"}


def test_admin_model_presets_and_guide_presets_expose_open_h3_2k(upscale_env):
    client, _, _ = upscale_env
    presets_resp = client.get("/admin/model-presets")
    assert presets_resp.status_code == 200
    presets = presets_resp.json()["data"]
    assert any(item["preset_id"] == "open-h3-regenerate-2k" for item in presets)

    bootstrap = client.get("/admin/bootstrap").json()
    assert any(item["preset_id"] == "open-h3-regenerate-2k" for item in bootstrap["modelPresets"])

    guides = client.get("/admin/guide-presets").json()["data"]
    assert any(item["id"] == "open-h3-regenerate-2k" for item in guides)


def test_open_h3_2k_end_to_end_reuses_gateway_output_and_binds_video_and_params(upscale_env):
    client, backend, _ = upscale_env

    # Step 1: Generate an initial standard video.
    first = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimaxh3",
            "context_ir": False,
            "ratio": "3:4",
            "resolution": "480P",
            "duration": 5,
            "content": [{"type": "text", "text": "anime girl holding a coffee mug"}],
        },
        headers={"Idempotency-Key": "src-video-1"},
    )
    assert first.status_code == 202, first.text
    first_task = wait_task(client, first.json()["id"])
    assert first_task["status"] == "completed", first_task
    source_output_url = first_task["outputs"][0]["url"]

    # Step 2: Upscale the generated video via same-origin gateway output URL (no loopback).
    async def fake_probe(path: Path):
        if "outputs" in path.parts:
            return {"width": 1664, "height": 2208, "duration": 5.04, "fps": 24.0, "has_audio": True}
        return {"width": 896, "height": 1184, "duration": 5.04, "fps": 24.0, "has_audio": True}

    with patch("media_gateway.video_preprocess.probe_video_info", side_effect=fake_probe), \
         patch("media_gateway.tasks.probe_video_info", side_effect=fake_probe):
        upscale_resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "duration": 5,
                "seed": 424242,
                "parameters": {"steps": "3", "sharp_curve": True, "strength": 0.9},
                "metadata": {"action": "upscale_2k", "source_task_id": first_task["id"]},
                "content": [
                    {"type": "text", "text": "<Video 1> faithfully upscale to 2K."},
                    {
                        "type": "video_url",
                        "video_url": {"url": "http://testserver" + source_output_url, "name": "source.mp4"},
                        "role": "reference_video",
                    },
                ],
            },
            headers={"Idempotency-Key": "upscale-from-output-1"},
        )
        assert upscale_resp.status_code == 202, upscale_resp.text
        upscale_tid = upscale_resp.json()["id"]
        upscale_task = wait_task(client, upscale_tid)

    assert upscale_task["status"] == "completed", upscale_task
    assert upscale_task["metadata"]["action"] == "upscale_2k"
    assert upscale_task["metadata"]["source_task_id"] == first_task["id"]
    assert upscale_task["outputs"][0]["width"] == 1664
    assert upscale_task["outputs"][0]["height"] == 2208
    assert upscale_task["outputs"][0]["duration"] == 5.04

    # Verify the submitted ComfyUI Open-H3-Regenerate-2K prompt graph bindings.
    graph = list(backend.jobs.values())[-1]
    assert graph["1"]["class_type"] == "LoadVideo"
    assert graph["1"]["inputs"]["file"].startswith(f"comfyui2api/{upscale_tid}/")
    assert graph["5"]["inputs"]["value"] == 1664
    assert graph["6"]["inputs"]["value"] == 2208
    assert graph["24"]["inputs"]["steps"] == "3"
    assert graph["24"]["inputs"]["sharp_curve"] is True
    assert graph["24"]["inputs"]["strength"] == 0.9
    assert graph["25"]["inputs"]["prompt"] == "<Video 1> faithfully upscale to 2K."
    assert graph["32"]["inputs"]["noise_seed"] == 424242
    assert graph["42"]["inputs"]["filename_prefix"] == f"media-gateway/{upscale_tid}"


def test_upscale_rejects_over_duration_video_and_allows_frame_rounding(upscale_env):
    client, backend, _ = upscale_env

    # Over total max_input_duration (60s) must fail fast with non-retryable MEDIA_DURATION_LIMIT.
    async def probe_too_long(_path: Path):
        return {"width": 1280, "height": 720, "duration": 65.0, "fps": 24.0, "has_audio": True}

    with patch("media_gateway.video_preprocess.probe_video_info", side_effect=probe_too_long):
        resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "content": [
                    {"type": "text", "text": "upscale 2k"},
                    {"type": "video_url", "video_url": {"url": fake_mp4_data_url(), "name": "long.mp4"}, "role": "reference_video"},
                ],
            },
            headers={"Idempotency-Key": "too-long-video"},
        )
        assert resp.status_code == 202, resp.text
        failed = wait_task(client, resp.json()["id"])

    assert failed["status"] == "failed", failed
    assert failed["error"]["code"] == "MEDIA_DURATION_LIMIT"
    assert failed["error"]["retryable"] is False
    assert backend.submit_calls == 0

    # A 5s H3 clip (121 frames @ 24fps = 5.04s) runs single-pass without chunking overhead.
    async def probe_five_second_h3(_path: Path):
        return {"width": 1280, "height": 720, "duration": 5.04, "fps": 24.0, "has_audio": True}

    with patch("media_gateway.video_preprocess.probe_video_info", side_effect=probe_five_second_h3), \
         patch("media_gateway.tasks.probe_video_info", side_effect=probe_five_second_h3):
        ok_resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "content": [
                    {"type": "text", "text": "upscale 5s clip"},
                    {"type": "video_url", "video_url": {"url": fake_mp4_data_url(), "name": "five.mp4"}, "role": "reference_video"},
                ],
            },
            headers={"Idempotency-Key": "five-second-h3-clip"},
        )
        assert ok_resp.status_code == 202, ok_resp.text
        done = wait_task(client, ok_resp.json()["id"])

    assert done["status"] == "completed", done
    assert backend.submit_calls == 1


def test_plan_video_chunks_is_frame_aligned_balanced_and_gapless():
    assert plan_video_chunks(5.04, fps=24.0, chunk_duration=5.0, chunk_overlap=0.5) == []

    for duration, fps in [(7.0, 24.0), (10.0, 24.0), (15.0, 24.0), (12.5, 30.0)]:
        chunks = plan_video_chunks(duration, fps=fps, chunk_duration=5.0, chunk_overlap=0.5)
        assert len(chunks) >= 2
        total_frames = int(round(duration * fps))
        assert chunks[0]["start_frame"] == 0
        assert chunks[-1]["end_frame"] == total_frames
        covered = 0
        for idx, chunk in enumerate(chunks):
            assert (chunk["frames"] - 1) % 4 == 0, chunk
            assert chunk["duration_sec"] <= 5.15
            if idx == 0:
                assert chunk["overlap_prev_frames"] == 0
                covered = chunk["frames"]
            else:
                prev = chunks[idx - 1]
                assert chunk["start_frame"] < prev["end_frame"]
                assert chunk["overlap_prev_frames"] == prev["end_frame"] - chunk["start_frame"]
                assert chunk["overlap_prev_sec"] >= 0.45
                covered += chunk["frames"] - chunk["overlap_prev_frames"]
        assert covered == total_frames


def test_long_video_auto_chunks_executes_all_chunks_and_merges_with_original_audio(upscale_env):
    client, backend, _ = upscale_env
    slice_calls: list[dict] = []
    merge_calls: list[dict] = []

    async def fake_probe(path: Path):
        if "outputs" in path.parts:
            return {"width": 2560, "height": 1440, "duration": 12.0, "fps": 24.0, "has_audio": True}
        return {"width": 1280, "height": 720, "duration": 12.0, "fps": 24.0, "has_audio": True}

    async def fake_slice(source: Path, destination: Path, **kwargs) -> Path:
        slice_calls.append({"source": source, "destination": destination, **kwargs})
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42chunk-input")
        return destination

    async def fake_merge(chunk_paths, chunks, *, original_source, destination, has_audio) -> Path:
        merge_calls.append({
            "chunk_paths": list(chunk_paths),
            "chunks": list(chunks),
            "original_source": original_source,
            "destination": destination,
            "has_audio": has_audio,
        })
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42merged-2k-video")
        return destination

    with patch("media_gateway.video_preprocess.probe_video_info", side_effect=fake_probe), \
         patch("media_gateway.video_preprocess.slice_video_chunk", side_effect=fake_slice), \
         patch("media_gateway.tasks.probe_video_info", side_effect=fake_probe), \
         patch("media_gateway.tasks.merge_upscaled_chunks", side_effect=fake_merge):
        resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "seed": 777777,
                "content": [
                    {"type": "text", "text": "<Video 1> upscale 12s clip cleanly."},
                    {"type": "video_url", "video_url": {"url": fake_mp4_data_url(), "name": "twelve.mp4"}, "role": "reference_video"},
                ],
            },
            headers={"Idempotency-Key": "chunked-12s-upscale"},
        )
        assert resp.status_code == 202, resp.text
        done = wait_task(client, resp.json()["id"])

    assert done["status"] == "completed", done
    assert len(slice_calls) == 3
    assert backend.submit_calls == 3
    assert len(merge_calls) == 1
    assert len(merge_calls[0]["chunk_paths"]) == 3
    assert merge_calls[0]["has_audio"] is True
    assert merge_calls[0]["original_source"] is not None and merge_calls[0]["original_source"].is_file()
    # Every chunk uses the exact same seed, target 2K size, and prompt for consistent appearance.
    for graph in backend.jobs.values():
        assert graph["5"]["inputs"]["value"] == 2560
        assert graph["6"]["inputs"]["value"] == 1440
        assert graph["32"]["inputs"]["noise_seed"] == 777777
        assert graph["25"]["inputs"]["prompt"] == "<Video 1> upscale 12s clip cleanly."
    assert len(done["outputs"]) == 1
    assert done["outputs"][0]["width"] == 2560
    assert done["outputs"][0]["height"] == 1440
    assert done["outputs"][0]["duration"] == 12.0


def test_chunked_video_breakpoint_retry_skips_completed_chunks(upscale_env):
    client, backend, _ = upscale_env
    backend.fail_on_submit_call = 2

    async def fake_probe(path: Path):
        if "outputs" in path.parts:
            return {"width": 2560, "height": 1440, "duration": 12.0, "fps": 24.0, "has_audio": True}
        return {"width": 1280, "height": 720, "duration": 12.0, "fps": 24.0, "has_audio": True}

    async def fake_slice(source: Path, destination: Path, **kwargs) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42chunk-input")
        return destination

    async def fake_merge(chunk_paths, chunks, *, original_source, destination, has_audio) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42merged-2k-video")
        return destination

    with patch("media_gateway.video_preprocess.probe_video_info", side_effect=fake_probe), \
         patch("media_gateway.video_preprocess.slice_video_chunk", side_effect=fake_slice), \
         patch("media_gateway.tasks.probe_video_info", side_effect=fake_probe), \
         patch("media_gateway.tasks.merge_upscaled_chunks", side_effect=fake_merge):
        resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "content": [
                    {"type": "text", "text": "retry chunk test"},
                    {"type": "video_url", "video_url": {"url": fake_mp4_data_url(), "name": "twelve.mp4"}, "role": "reference_video"},
                ],
            },
            headers={"Idempotency-Key": "chunked-retry-12s"},
        )
        assert resp.status_code == 202
        tid = resp.json()["id"]
        failed = wait_task(client, tid)
        assert failed["status"] == "failed", failed
        assert backend.submit_calls == 2  # chunk 1 succeeded, chunk 2 failed during submit

        # Recover ComfyUI and retry -> chunk 1 is reused, only chunks 2 and 3 execute!
        backend.fail_on_submit_call = None
        retried = client.post(f"/v1/tasks/{tid}/retry")
        assert retried.status_code == 202, retried.text
        done = wait_task(client, tid)

    assert done["status"] == "completed", done
    assert backend.submit_calls == 4  # 1 (chunk 1) + 1 (chunk 2 failed) + 1 (chunk 2 retry) + 1 (chunk 3)
    assert len(backend.jobs) == 3  # exactly 3 accepted jobs total, chunk 1 never resubmitted!


def test_capabilities_rejects_invalid_chunk_config(upscale_env):
    _, _, app = upscale_env
    preset = open_h3_regenerate_2k_preset()["model"]
    preset["id"] = "bad-chunk-model"
    preset["comfyui_instance_id"] = app.state.admin.list_comfyui_instances()[0]["id"]
    preset["ir_use_all"] = True
    preset["config_json"]["chunk_duration"] = 4
    preset["config_json"]["chunk_overlap"] = 2.5
    with pytest.raises(ValueError, match="chunk_overlap"):
        app.state.admin.upsert("video_models", preset)


def test_upscale_injects_silent_audio_for_silent_input_video(upscale_env):
    client, backend, _ = upscale_env
    mux_calls: list[tuple[Path, Path]] = []

    async def probe_silent(path: Path):
        if "outputs" in path.parts:
            return {"width": 2560, "height": 1440, "duration": 4.2, "fps": 24.0, "has_audio": True}
        return {"width": 1280, "height": 720, "duration": 4.2, "fps": 24.0, "has_audio": False}

    async def fake_ensure_audio(source: Path, destination: Path) -> Path:
        mux_calls.append((source, destination))
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42muxed-with-silent-audio")
        return destination

    with patch("media_gateway.video_preprocess.probe_video_info", side_effect=probe_silent), \
         patch("media_gateway.video_preprocess.ensure_video_has_audio", side_effect=fake_ensure_audio), \
         patch("media_gateway.tasks.probe_video_info", side_effect=probe_silent):
        resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "content": [
                    {"type": "text", "text": "upscale silent clip"},
                    {"type": "video_url", "video_url": {"url": fake_mp4_data_url(), "name": "silent.mp4"}, "role": "reference_video"},
                ],
            },
            headers={"Idempotency-Key": "silent-video-upscale"},
        )
        assert resp.status_code == 202, resp.text
        done = wait_task(client, resp.json()["id"])

    assert done["status"] == "completed", done
    assert len(mux_calls) == 1
    assert backend.uploads[-1]["name"].endswith("-with-audio.mp4")
    graph = list(backend.jobs.values())[-1]
    assert graph["1"]["inputs"]["file"].endswith("-with-audio.mp4")
    assert graph["5"]["inputs"]["value"] == 2560
    assert graph["6"]["inputs"]["value"] == 1440


def test_upscale_rejects_image_input_and_invalid_parameters(upscale_env):
    client, _, _ = upscale_env

    # Image input should be rejected with 422 because upscale only accepts 1 video.
    bad_media = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimax-h3-upscale-2k",
            "context_ir": False,
            "content": [
                {"type": "text", "text": "upscale image"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}, "role": "reference_image"},
            ],
        },
        headers={"Idempotency-Key": "bad-upscale-media"},
    )
    assert bad_media.status_code == 422, bad_media.text

    # Invalid steps enum rejected by parameters_schema.
    bad_param = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimax-h3-upscale-2k",
            "context_ir": False,
            "parameters": {"steps": "99"},
            "content": [
                {"type": "text", "text": "upscale video"},
                {"type": "video_url", "video_url": {"url": fake_mp4_data_url(), "name": "a.mp4"}, "role": "reference_video"},
            ],
        },
        headers={"Idempotency-Key": "bad-upscale-param"},
    )
    assert bad_param.status_code == 422, bad_param.text

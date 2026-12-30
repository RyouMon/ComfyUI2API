from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from tests.support.upscaling import fake_mp4_data_url, wait_task


def test_should_bind_video_and_parameters_when_upscaling_gateway_output(upscale_env):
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
            return {
                "width": 1664,
                "height": 2208,
                "duration": 5.04,
                "fps": 24.0,
                "has_audio": True,
            }
        return {
            "width": 896,
            "height": 1184,
            "duration": 5.04,
            "fps": 24.0,
            "has_audio": True,
        }

    with (
        patch("comfyui2api.media.videos.probe_video_info", side_effect=fake_probe),
        patch(
            "comfyui2api.generation.manager.probe_video_info", side_effect=fake_probe
        ),
    ):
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
                "metadata": {
                    "action": "upscale_2k",
                    "source_task_id": first_task["id"],
                },
                "content": [
                    {"type": "text", "text": "<Video 1> faithfully upscale to 2K."},
                    {
                        "type": "video_url",
                        "video_url": {
                            "url": "http://testserver" + source_output_url,
                            "name": "source.mp4",
                        },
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


def test_should_reject_excess_duration_when_allowing_frame_rounding(upscale_env):
    client, backend, _ = upscale_env

    # Over total max_input_duration (60s) must fail fast with non-retryable MEDIA_DURATION_LIMIT.
    async def probe_too_long(_path: Path):
        return {
            "width": 1280,
            "height": 720,
            "duration": 65.0,
            "fps": 24.0,
            "has_audio": True,
        }

    with patch("comfyui2api.media.videos.probe_video_info", side_effect=probe_too_long):
        resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "content": [
                    {"type": "text", "text": "upscale 2k"},
                    {
                        "type": "video_url",
                        "video_url": {"url": fake_mp4_data_url(), "name": "long.mp4"},
                        "role": "reference_video",
                    },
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
        return {
            "width": 1280,
            "height": 720,
            "duration": 5.04,
            "fps": 24.0,
            "has_audio": True,
        }

    with (
        patch(
            "comfyui2api.media.videos.probe_video_info",
            side_effect=probe_five_second_h3,
        ),
        patch(
            "comfyui2api.generation.manager.probe_video_info",
            side_effect=probe_five_second_h3,
        ),
    ):
        ok_resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "content": [
                    {"type": "text", "text": "upscale 5s clip"},
                    {
                        "type": "video_url",
                        "video_url": {"url": fake_mp4_data_url(), "name": "five.mp4"},
                        "role": "reference_video",
                    },
                ],
            },
            headers={"Idempotency-Key": "five-second-h3-clip"},
        )
        assert ok_resp.status_code == 202, ok_resp.text
        done = wait_task(client, ok_resp.json()["id"])

    assert done["status"] == "completed", done
    assert backend.submit_calls == 1


def test_should_reject_request_when_upscale_input_or_parameters_are_invalid(
    upscale_env,
):
    client, _, _ = upscale_env

    # Image input should be rejected with 422 because upscale only accepts 1 video.
    bad_media = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimax-h3-upscale-2k",
            "context_ir": False,
            "content": [
                {"type": "text", "text": "upscale image"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="},
                    "role": "reference_image",
                },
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
                {
                    "type": "video_url",
                    "video_url": {"url": fake_mp4_data_url(), "name": "a.mp4"},
                    "role": "reference_video",
                },
            ],
        },
        headers={"Idempotency-Key": "bad-upscale-param"},
    )
    assert bad_param.status_code == 422, bad_param.text

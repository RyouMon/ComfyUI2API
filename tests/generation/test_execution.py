from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from tests.support.upscaling import fake_mp4_data_url, wait_task


def test_should_merge_with_original_audio_when_executing_long_video_chunks(upscale_env):
    client, backend, _ = upscale_env
    slice_calls: list[dict] = []
    merge_calls: list[dict] = []

    async def fake_probe(path: Path):
        if "outputs" in path.parts:
            return {
                "width": 2560,
                "height": 1440,
                "duration": 12.0,
                "fps": 24.0,
                "has_audio": True,
            }
        return {
            "width": 1280,
            "height": 720,
            "duration": 12.0,
            "fps": 24.0,
            "has_audio": True,
        }

    async def fake_slice(source: Path, destination: Path, **kwargs) -> Path:
        slice_calls.append({"source": source, "destination": destination, **kwargs})
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42chunk-input")
        return destination

    async def fake_merge(
        chunk_paths, chunks, *, original_source, destination, has_audio
    ) -> Path:
        merge_calls.append(
            {
                "chunk_paths": list(chunk_paths),
                "chunks": list(chunks),
                "original_source": original_source,
                "destination": destination,
                "has_audio": has_audio,
            }
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42merged-2k-video")
        return destination

    with (
        patch("comfyui2api.media.videos.probe_video_info", side_effect=fake_probe),
        patch("comfyui2api.media.videos.slice_video_chunk", side_effect=fake_slice),
        patch(
            "comfyui2api.generation.manager.probe_video_info", side_effect=fake_probe
        ),
        patch(
            "comfyui2api.generation.manager.merge_upscaled_chunks",
            side_effect=fake_merge,
        ),
    ):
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
                    {
                        "type": "video_url",
                        "video_url": {"url": fake_mp4_data_url(), "name": "twelve.mp4"},
                        "role": "reference_video",
                    },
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
    assert (
        merge_calls[0]["original_source"] is not None
        and merge_calls[0]["original_source"].is_file()
    )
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


def test_should_skip_completed_chunks_when_retrying_upscale(upscale_env):
    client, backend, _ = upscale_env
    backend.fail_on_submit_call = 2

    async def fake_probe(path: Path):
        if "outputs" in path.parts:
            return {
                "width": 2560,
                "height": 1440,
                "duration": 12.0,
                "fps": 24.0,
                "has_audio": True,
            }
        return {
            "width": 1280,
            "height": 720,
            "duration": 12.0,
            "fps": 24.0,
            "has_audio": True,
        }

    async def fake_slice(source: Path, destination: Path, **kwargs) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42chunk-input")
        return destination

    async def fake_merge(
        chunk_paths, chunks, *, original_source, destination, has_audio
    ) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42merged-2k-video")
        return destination

    with (
        patch("comfyui2api.media.videos.probe_video_info", side_effect=fake_probe),
        patch("comfyui2api.media.videos.slice_video_chunk", side_effect=fake_slice),
        patch(
            "comfyui2api.generation.manager.probe_video_info", side_effect=fake_probe
        ),
        patch(
            "comfyui2api.generation.manager.merge_upscaled_chunks",
            side_effect=fake_merge,
        ),
    ):
        resp = client.post(
            "/v1/videos/generations",
            json={
                "model": "minimax-h3-upscale-2k",
                "context_ir": False,
                "ratio": "auto",
                "resolution": "2K",
                "content": [
                    {"type": "text", "text": "retry chunk test"},
                    {
                        "type": "video_url",
                        "video_url": {"url": fake_mp4_data_url(), "name": "twelve.mp4"},
                        "role": "reference_video",
                    },
                ],
            },
            headers={"Idempotency-Key": "chunked-retry-12s"},
        )
        assert resp.status_code == 202
        tid = resp.json()["id"]
        failed = wait_task(client, tid)
        assert failed["status"] == "failed", failed
        assert (
            backend.submit_calls == 2
        )  # chunk 1 succeeded, chunk 2 failed during submit

        # Recover ComfyUI and retry -> chunk 1 is reused, only chunks 2 and 3 execute!
        backend.fail_on_submit_call = None
        retried = client.post(f"/v1/tasks/{tid}/retry")
        assert retried.status_code == 202, retried.text
        done = wait_task(client, tid)

    assert done["status"] == "completed", done
    assert (
        backend.submit_calls == 4
    )  # 1 (chunk 1) + 1 (chunk 2 failed) + 1 (chunk 2 retry) + 1 (chunk 3)
    assert (
        len(backend.jobs) == 3
    )  # exactly 3 accepted jobs total, chunk 1 never resubmitted!

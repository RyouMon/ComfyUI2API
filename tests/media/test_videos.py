from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from comfyui2api.media.videos import plan_video_chunks
from tests.support.upscaling import fake_mp4_data_url, wait_task


def test_should_align_gapless_chunks_when_splitting_long_video():
    assert (
        plan_video_chunks(5.04, fps=24.0, chunk_duration=5.0, chunk_overlap=0.5) == []
    )

    for duration, fps in [(7.0, 24.0), (10.0, 24.0), (15.0, 24.0), (12.5, 30.0)]:
        chunks = plan_video_chunks(
            duration, fps=fps, chunk_duration=5.0, chunk_overlap=0.5
        )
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
                assert (
                    chunk["overlap_prev_frames"]
                    == prev["end_frame"] - chunk["start_frame"]
                )
                assert chunk["overlap_prev_sec"] >= 0.45
                covered += chunk["frames"] - chunk["overlap_prev_frames"]
        assert covered == total_frames


def test_should_inject_silent_audio_when_input_video_has_no_audio(upscale_env):
    client, backend, _ = upscale_env
    mux_calls: list[tuple[Path, Path]] = []

    async def probe_silent(path: Path):
        if "outputs" in path.parts:
            return {
                "width": 2560,
                "height": 1440,
                "duration": 4.2,
                "fps": 24.0,
                "has_audio": True,
            }
        return {
            "width": 1280,
            "height": 720,
            "duration": 4.2,
            "fps": 24.0,
            "has_audio": False,
        }

    async def fake_ensure_audio(source: Path, destination: Path) -> Path:
        mux_calls.append((source, destination))
        destination.write_bytes(b"\x00\x00\x00\x18ftypmp42muxed-with-silent-audio")
        return destination

    with (
        patch("comfyui2api.media.videos.probe_video_info", side_effect=probe_silent),
        patch(
            "comfyui2api.media.videos.ensure_video_has_audio",
            side_effect=fake_ensure_audio,
        ),
        patch(
            "comfyui2api.generation.manager.probe_video_info", side_effect=probe_silent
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
                    {"type": "text", "text": "upscale silent clip"},
                    {
                        "type": "video_url",
                        "video_url": {"url": fake_mp4_data_url(), "name": "silent.mp4"},
                        "role": "reference_video",
                    },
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

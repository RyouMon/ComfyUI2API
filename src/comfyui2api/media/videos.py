from __future__ import annotations

import asyncio
import json
import math
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from comfyui2api.core.exceptions import MediaInputError
from comfyui2api.core.paths import task_input_path
from comfyui2api.core.video_dimensions import stream_dimensions


class VideoPreprocessError(MediaInputError):
    def __init__(self, message: str, code: str = "MEDIA_PREPROCESS_FAILED"):
        super().__init__(message)
        self.code = code


def _parse_rate(value: Any) -> float | None:
    text = str(value or "").strip()
    if not text or text == "0/0":
        return None
    try:
        if "/" in text:
            num, den = text.split("/", 1)
            numerator, denominator = float(num), float(den)
            if denominator <= 0:
                return None
            rate = numerator / denominator
        else:
            rate = float(text)
    except (ValueError, ZeroDivisionError):
        return None
    return rate if math.isfinite(rate) and rate > 0 else None


def _video_duration(payload: dict, streams: list) -> float | None:
    duration_candidates: list[float] = []
    fmt = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    for raw_duration in [
        fmt.get("duration"),
        *(s.get("duration") for s in streams if isinstance(s, dict)),
    ]:
        if raw_duration in (None, "", "N/A"):
            continue
        try:
            value = float(raw_duration)
        except (ValueError, TypeError):
            continue
        if math.isfinite(value) and value > 0:
            duration_candidates.append(value)
    duration = max(duration_candidates) if duration_candidates else None
    return duration


def _video_streams(streams: list) -> tuple[dict | None, bool]:
    video_stream = next(
        (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
        None,
    )
    has_audio = any(
        isinstance(s, dict) and s.get("codec_type") == "audio" for s in streams
    )
    return video_stream, has_audio


async def probe_video_info(path: Path) -> dict[str, Any] | None:
    """Inspect video display dimensions, duration, fps, and audio presence via ffprobe."""
    try:
        process = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return None
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), 30)
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.communicate()
        raise
    if process.returncode != 0:
        return None
    try:
        payload = json.loads(stdout)
    except (ValueError, TypeError):
        return None
    streams = payload.get("streams") or []
    if not isinstance(streams, list):
        return None
    video_stream, has_audio = _video_streams(streams)

    width: int | None = None
    height: int | None = None
    fps: float | None = None
    if video_stream is not None:
        width, height = stream_dimensions(video_stream) or (None, None)
        fps = _parse_rate(video_stream.get("avg_frame_rate")) or _parse_rate(
            video_stream.get("r_frame_rate")
        )

    duration = _video_duration(payload, streams)

    if width is None and height is None and duration is None:
        return None
    return {
        "width": width,
        "height": height,
        "duration": duration,
        "fps": round(fps, 3) if fps is not None else None,
        "has_audio": has_audio,
    }


def plan_video_chunks(
    duration: float,
    *,
    fps: float | None = None,
    chunk_duration: float = 5.0,
    chunk_overlap: float = 0.5,
) -> list[dict[str, Any]]:
    """Plan evenly balanced, 4k+1 frame-aligned overlapping chunks for long videos.

    Returns an empty list when the video fits comfortably inside a single pass.
    Aligning every chunk length to 4k+1 frames matches MiniMax H3's 4x temporal
    VAE stride so upscaled chunks return exact frame counts without A/V drift.
    """
    if not math.isfinite(duration) or duration <= 0:
        return []
    window = max(2.0, float(chunk_duration))
    if duration <= window + 0.25:
        return []
    overlap = max(0.0, min(float(chunk_overlap), window * 0.4))
    fps_val = (
        float(fps)
        if (
            fps is not None and math.isfinite(float(fps)) and 1.0 <= float(fps) <= 120.0
        )
        else 24.0
    )

    total_frames = max(9, int(round(duration * fps_val)))
    max_k = max(2, int(math.floor((window * fps_val + 1.0) / 4.0)))
    max_chunk_frames = 4 * max_k + 1
    tolerance_frames = max(4, int(round(0.25 * fps_val)))
    if total_frames <= max_chunk_frames + tolerance_frames:
        return []

    ov_frames = max(0, min(int(round(overlap * fps_val)), max_chunk_frames // 3))
    eff_step_max = max(4, max_chunk_frames - ov_frames)
    n_chunks = max(2, int(math.ceil((total_frames - ov_frames) / eff_step_max)))
    target_len = (total_frames + (n_chunks - 1) * ov_frames) / n_chunks
    k = max(2, min(max_k, int(math.ceil((target_len - 1.0) / 4.0))))
    chunk_frames = min(total_frames, 4 * k + 1)

    span = max(0, total_frames - chunk_frames)
    chunks: list[dict[str, Any]] = []
    prev_end = 0
    for index in range(n_chunks):
        if index == 0:
            start_frame = 0
        elif index == n_chunks - 1:
            start_frame = span
        else:
            start_frame = int(round(index * span / (n_chunks - 1)))
        end_frame = min(total_frames, start_frame + chunk_frames)
        frames = end_frame - start_frame
        overlap_prev_frames = 0 if index == 0 else max(0, prev_end - start_frame)
        chunks.append(
            {
                "index": index,
                "start_frame": start_frame,
                "end_frame": end_frame,
                "frames": frames,
                "fps": round(fps_val, 3),
                "start_sec": round(start_frame / fps_val, 6),
                "duration_sec": round(frames / fps_val, 6),
                "overlap_prev_frames": overlap_prev_frames,
                "overlap_prev_sec": round(overlap_prev_frames / fps_val, 6),
                "input_path": None,
                "output_path": None,
            }
        )
        prev_end = end_frame
    return chunks


async def _run_ffmpeg(
    args: list[str], *, error_prefix: str, timeout: float = 300
) -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            "ffmpeg",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise VideoPreprocessError(
            f"{error_prefix}需要安装 FFmpeg", "MEDIA_TOOL_MISSING"
        ) from exc
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.communicate()
        raise
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()[-800:]
        raise VideoPreprocessError(
            f"{error_prefix}失败：{detail or 'ffmpeg 退出异常'}",
            "MEDIA_PREPROCESS_FAILED",
        )


async def ensure_video_has_audio(source: Path, destination: Path) -> Path:
    """Mux a 32kHz stereo silent audio stream without re-encoding the video track."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.stem + ".tmp.mp4")
    try:
        await _run_ffmpeg(
            [
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(source),
                "-f",
                "lavfi",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=32000",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(temp),
            ],
            error_prefix="无音轨视频补静音轨",
            timeout=120,
        )
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    if not temp.is_file():
        raise VideoPreprocessError(
            "无音轨视频补静音轨失败：未生成输出文件", "MEDIA_PREPROCESS_FAILED"
        )
    temp.replace(destination)
    return destination


async def slice_video_chunk(
    source: Path,
    destination: Path,
    *,
    start_sec: float,
    duration_sec: float,
    frames: int,
    fps: float,
    has_audio: bool,
    ensure_audio: bool = True,
) -> Path:
    """Extract a frame-accurate intermediate chunk (with audio or silent track) for ComfyUI."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.stem + ".tmp.mp4")
    args: list[str] = [
        "-v",
        "error",
        "-nostdin",
        "-y",
        "-i",
        str(source),
    ]
    if not has_audio and ensure_audio:
        args.extend(
            ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=32000"]
        )
    args.extend(
        [
            "-ss",
            f"{max(0.0, float(start_sec)):.6f}",
            "-t",
            f"{max(0.1, float(duration_sec)):.6f}",
            "-map",
            "0:v:0",
        ]
    )
    if has_audio:
        args.extend(["-map", "0:a:0"])
    elif ensure_audio:
        args.extend(["-map", "1:a:0"])
    args.extend(
        [
            "-vf",
            f"fps={fps:.6g}",
            "-frames:v",
            str(max(1, int(frames))),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "12",
            "-pix_fmt",
            "yuv420p",
        ]
    )
    if has_audio or ensure_audio:
        args.extend(["-c:a", "aac", "-b:a", "192k"])
    if not has_audio and ensure_audio:
        args.append("-shortest")
    args.extend(["-movflags", "+faststart", str(temp)])
    try:
        await _run_ffmpeg(args, error_prefix="长视频分片切割", timeout=180)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    if not temp.is_file():
        raise VideoPreprocessError(
            "长视频分片切割失败：未生成分片文件", "MEDIA_PREPROCESS_FAILED"
        )
    temp.replace(destination)
    return destination


def _chunk_filters(
    info: dict,
    target_w: int | None,
    target_h: int | None,
    target_fps: float,
    usable_dur: float,
) -> list[str]:
    chain = []
    if (
        isinstance(target_w, int)
        and isinstance(target_h, int)
        and target_w > 0
        and target_h > 0
        and (info.get("width") != target_w or info.get("height") != target_h)
    ):
        chain.append(f"scale={target_w}:{target_h}:flags=lanczos")
    chain.extend(
        [
            f"trim=duration={usable_dur:.6f}",
            "setpts=PTS-STARTPTS",
            f"fps={target_fps:.6g}",
            "format=yuv420p",
        ]
    )
    return chain


def _trim_chunks(chunks: list, probed: list) -> tuple[list[str], list[float]]:
    first_info = next((item for item in probed if isinstance(item, dict)), None) or {}
    target_fps = float(chunks[0].get("fps") or first_info.get("fps") or 24.0)
    target_w = first_info.get("width")
    target_h = first_info.get("height")

    filter_parts: list[str] = []
    usable_durs: list[float] = []
    for index, chunk in enumerate(chunks):
        expected_dur = max(0.1, float(chunk.get("duration_sec") or 0.1))
        info = (
            probed[index]
            if index < len(probed) and isinstance(probed[index], dict)
            else {}
        )
        actual_dur = float(info["duration"]) if info.get("duration") else expected_dur
        usable_dur = max(0.1, min(actual_dur, expected_dur))
        usable_durs.append(usable_dur)
        chain = _chunk_filters(info, target_w, target_h, target_fps, usable_dur)
        filter_parts.append(f"[{index}:v]" + ",".join(chain) + f"[v{index}]")
    return filter_parts, usable_durs


def _join_chunks(
    chunks: list, filter_parts: list[str], usable_durs: list[float]
) -> tuple[str, float]:
    current_label = "v0"
    timeline_dur = usable_durs[0]
    for index in range(1, len(chunks)):
        planned_ov = max(0.0, float(chunks[index].get("overlap_prev_sec") or 0.0))
        ov = min(planned_ov, timeline_dur * 0.45, usable_durs[index] * 0.45)
        next_label = f"m{index}"
        if ov >= 0.04:
            offset = max(0.0, timeline_dur - ov)
            filter_parts.append(
                f"[{current_label}][v{index}]xfade=transition=fade:duration={ov:.6f}:offset={offset:.6f}[{next_label}]"
            )
            timeline_dur = offset + usable_durs[index]
        else:
            filter_parts.append(
                f"[{current_label}][v{index}]concat=n=2:v=1:a=0[{next_label}]"
            )
            timeline_dur += usable_durs[index]
        current_label = next_label
    return current_label, timeline_dur


async def merge_upscaled_chunks(
    chunk_paths: list[Path],
    chunks: list[dict[str, Any]],
    *,
    original_source: Path | None,
    destination: Path,
    has_audio: bool,
) -> Path:
    """Trim padded tail frames, crossfade overlapping chunk boundaries, and mux original audio."""
    if not chunk_paths:
        raise VideoPreprocessError(
            "没有可合并的超分视频分片", "MEDIA_PREPROCESS_FAILED"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if len(chunk_paths) == 1:
        temp = destination.with_name(destination.stem + ".tmp.mp4")
        shutil.copy2(chunk_paths[0], temp)
        temp.replace(destination)
        return destination

    probed = [await probe_video_info(path) for path in chunk_paths]
    filter_parts, usable_durs = _trim_chunks(chunks, probed)

    current_label, timeline_dur = _join_chunks(chunks, filter_parts, usable_durs)

    temp = destination.with_name(destination.stem + ".tmp.mp4")
    args: list[str] = ["-v", "error", "-nostdin", "-y"]
    for path in chunk_paths:
        args.extend(["-i", str(path)])
    use_original_audio = bool(
        has_audio and original_source is not None and original_source.is_file()
    )
    if use_original_audio:
        args.extend(["-i", str(original_source)])
    args.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            f"[{current_label}]",
        ]
    )
    if use_original_audio:
        args.extend(
            [
                "-map",
                f"{len(chunk_paths)}:a:0",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-t",
                f"{timeline_dur:.6f}",
            ]
        )
    args.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(temp),
        ]
    )
    try:
        await _run_ffmpeg(args, error_prefix="2K 超分视频分片合并", timeout=300)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    if not temp.is_file():
        raise VideoPreprocessError(
            "2K 超分视频分片合并失败：未生成合并文件", "MEDIA_PREPROCESS_FAILED"
        )
    temp.replace(destination)
    return destination


@dataclass(frozen=True)
class _VideoPolicy:
    role: str
    auto_chunk: bool
    chunk_duration: float
    chunk_overlap: float
    raw_limit: float | None
    ensure_audio: bool


async def _slice_chunks(
    planned_chunks: list, task_dir: Path, path: Path, info: dict, ensure_audio: bool
) -> None:
    chunks_dir = task_dir / "inputs" / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    for chunk in planned_chunks:
        chunk_dest = chunks_dir / f"chunk-{chunk['index'] + 1:02d}.mp4"
        await slice_video_chunk(
            path,
            chunk_dest,
            start_sec=chunk["start_sec"],
            duration_sec=chunk["duration_sec"],
            frames=chunk["frames"],
            fps=chunk["fps"],
            has_audio=bool(info.get("has_audio")),
            ensure_audio=ensure_audio,
        )
        chunk["input_path"] = chunk_dest.relative_to(task_dir).as_posix()


async def _prepare_video_source(
    request: dict,
    entry: dict,
    path: Path,
    task_dir: Path,
    info: dict,
    planned_chunks: list,
    ensure_audio: bool,
) -> bool:
    silent_injected = False
    if planned_chunks:
        await _slice_chunks(planned_chunks, task_dir, path, info, ensure_audio)
        request["video_chunks"] = planned_chunks
        request["video_chunk_source_path"] = str(entry["path"])
    elif ensure_audio and info.get("has_audio") is False:
        dest = path.parent / f"{path.stem}-with-audio.mp4"
        await ensure_video_has_audio(path, dest)
        entry["path"] = dest.relative_to(task_dir).as_posix()
        entry["mime_type"] = "video/mp4"
        entry["silent_audio_injected"] = True
        silent_injected = True
    return silent_injected


def _plan_chunks(
    info: dict,
    limit: float | None,
    index: int,
    auto_chunk: bool,
    chunk_duration: float,
    chunk_overlap: float,
) -> list:
    duration = info.get("duration")
    if limit is not None and duration is not None and duration > limit + 0.25:
        raise VideoPreprocessError(
            f"输入视频时长 {duration:.1f}s 超过当前模型上限 {limit:g}s，未截断也未提交生成，请先裁剪后再超分。",
            "MEDIA_DURATION_LIMIT",
        )

    planned_chunks: list[dict[str, Any]] = []
    if index == 0 and auto_chunk and duration is not None:
        planned_chunks = plan_video_chunks(
            duration,
            fps=info.get("fps"),
            chunk_duration=chunk_duration,
            chunk_overlap=chunk_overlap,
        )
    return planned_chunks


def _video_policy(request: dict) -> _VideoPolicy:
    config = (
        request.get("profile_config")
        if isinstance(request.get("profile_config"), dict)
        else {}
    )
    role = str(config.get("role") or "").strip().lower()
    auto_chunk = bool(config.get("auto_chunk", False))
    chunk_duration = float(config.get("chunk_duration") or 5.0)
    chunk_overlap = float(
        config.get("chunk_overlap") if config.get("chunk_overlap") is not None else 0.5
    )
    raw_limit = config.get("max_input_duration")
    if raw_limit is None and role == "video_upscale":
        raw_limit = 60.0 if auto_chunk else 6.0
    ensure_audio = bool(config.get("ensure_audio_track", role == "video_upscale"))
    return _VideoPolicy(
        role, auto_chunk, chunk_duration, chunk_overlap, raw_limit, ensure_audio
    )


def _record_primary_video(
    request: dict,
    info: dict,
    planned_chunks: list,
    silent_injected: bool,
    policy: _VideoPolicy,
) -> None:
    duration = info.get("duration")
    request["input_video_meta"] = {
        **info,
        "silent_audio_injected": silent_injected,
        "chunk_count": len(planned_chunks) if planned_chunks else 1,
    }
    if policy.role == "video_upscale" and duration is not None:
        request["input_video_duration"] = round(float(duration), 3)


async def prepare_video_inputs(
    request: dict[str, Any], task_dir: Path
) -> dict[str, Any]:
    """Enforce video duration limits, plan/slice chunks for long videos, and ensure audio tracks."""
    if request.get("media_type", "video") != "video":
        return request
    videos = request.get("videos") or []
    if not videos:
        return request
    policy = _video_policy(request)
    if (
        policy.raw_limit is None
        and not policy.ensure_audio
        and not policy.auto_chunk
        and policy.role != "video_upscale"
    ):
        return request

    limit = float(policy.raw_limit) if policy.raw_limit is not None else None
    for index, entry in enumerate(videos):
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        path = task_input_path(task_dir, entry)
        info = await probe_video_info(path)
        if info is None:
            continue
        planned_chunks = _plan_chunks(
            info,
            limit,
            index,
            policy.auto_chunk,
            policy.chunk_duration,
            policy.chunk_overlap,
        )

        silent_injected = await _prepare_video_source(
            request, entry, path, task_dir, info, planned_chunks, policy.ensure_audio
        )

        if index == 0:
            _record_primary_video(
                request, info, planned_chunks, silent_injected, policy
            )
    return request

from __future__ import annotations

import asyncio
import json
import math
import re
from pathlib import Path
from typing import Any

from PIL import Image

from .media import task_input_path

_RATIO_RE = re.compile(r"^([1-9][0-9]*):([1-9][0-9]*)$")

STANDARD_ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "1:1": (1, 1),
    "2:3": (2, 3),
    "3:2": (3, 2),
    "3:4": (3, 4),
    "4:3": (4, 3),
    "9:16": (9, 16),
    "16:9": (16, 9),
    "21:9": (21, 9),
}


def parse_ratio(value: Any) -> tuple[int, int] | None:
    match = _RATIO_RE.fullmatch(str(value or "").strip())
    if not match:
        return None
    w, h = int(match.group(1)), int(match.group(2))
    return (w, h) if w > 0 and h > 0 else None


def reduced_ratio(width: int, height: int) -> str:
    w, h = max(1, int(width)), max(1, int(height))
    divisor = math.gcd(w, h)
    return f"{w // divisor}:{h // divisor}"


def nearest_named_ratio(width: float, height: float, choices: dict[str, tuple[int, int]] = STANDARD_ASPECT_RATIOS) -> str:
    aspect = max(1e-6, float(width) / max(1e-6, float(height)))
    return min(
        choices,
        key=lambda name: abs(math.log(aspect / (choices[name][0] / choices[name][1]))),
    )


def dimensions_for_aspect(
    aspect_w: float,
    aspect_h: float,
    area: float,
    *,
    min_dim: int,
    max_dim: int,
    step: int,
) -> tuple[int, int]:
    ratio = max(1e-6, float(aspect_w) / max(1e-6, float(aspect_h)))
    raw_w = math.sqrt(area * ratio)
    raw_h = math.sqrt(area / ratio)
    if raw_w > max_dim or raw_h > max_dim:
        shrink = min(max_dim / raw_w, max_dim / raw_h)
        raw_w *= shrink
        raw_h *= shrink
    min_aligned = math.ceil(min_dim / step) * step
    max_aligned = math.floor(max_dim / step) * step
    if min_aligned > max_aligned:
        min_aligned = min_dim
        max_aligned = max_dim
    width = max(min_aligned, min(max_aligned, int(round(raw_w / step) * step)))
    height = max(min_aligned, min(max_aligned, int(round(raw_h / step) * step)))
    return width, height


def format_resolved_ratio(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    known_ratios: dict[str, tuple[int, int]] = STANDARD_ASPECT_RATIOS,
) -> str:
    exact = reduced_ratio(src_w, src_h)
    if exact in known_ratios:
        return exact
    src_aspect = src_w / max(1, src_h)
    for name, (a, b) in known_ratios.items():
        target = a / b
        if abs(src_aspect - target) / target <= 0.005:
            return name
    return reduced_ratio(out_w, out_h)


def image_display_dimensions(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        width, height = image.size
        orientation = image.getexif().get(274)
    if orientation in {5, 6, 7, 8}:
        return height, width
    return width, height


async def video_display_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        process = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,sample_aspect_ratio:stream_tags=rotate:stream_side_data=rotation",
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
        streams = payload.get("streams") or []
        if not streams:
            return None
        stream = streams[0]
        width = float(stream["width"])
        height = float(stream["height"])
        if width <= 0 or height <= 0:
            return None
        sar = str(stream.get("sample_aspect_ratio") or "").strip()
        if ":" in sar:
            parts = sar.split(":", 1)
            sar_n, sar_d = float(parts[0]), float(parts[1])
            if sar_n > 0 and sar_d > 0:
                width *= sar_n / sar_d
        rotation = 0
        tags = stream.get("tags") or {}
        if tags.get("rotate") not in (None, ""):
            rotation = int(round(float(tags["rotate"])))
        else:
            for item in stream.get("side_data_list") or []:
                if isinstance(item, dict) and item.get("rotation") not in (None, ""):
                    rotation = int(round(float(item["rotation"])))
                    break
        if abs(rotation) % 180 == 90:
            width, height = height, width
        return max(1, int(round(width))), max(1, int(round(height)))
    except (ValueError, TypeError, KeyError, ZeroDivisionError):
        return None


def _target_area_and_limits(request: dict[str, Any]) -> tuple[float, int, int, int]:
    from .workflow import MAX_DIMENSION, MIN_DIMENSION, RESOLUTION_MEGAPIXELS

    media_type = request.get("media_type", "video")
    resolution = str(request.get("resolution") or "")
    if media_type == "image":
        dim = request.get("custom_dimensions") or {"min": 512, "max": 4096, "step": 16}
        area = float(resolution[:-2]) * 1048576 if resolution.upper().endswith("MP") else 1048576.0
        return area, int(dim.get("min", 512)), int(dim.get("max", 4096)), int(dim.get("step", 16))
    megapixels = RESOLUTION_MEGAPIXELS.get(resolution.upper(), RESOLUTION_MEGAPIXELS["480P"])
    return megapixels * 1048576.0, MIN_DIMENSION, MAX_DIMENSION, 32


def _primary_visual_entry(request: dict[str, Any]) -> tuple[str, int, dict[str, Any]] | None:
    images = request.get("images") or []
    videos = request.get("videos") or []
    if request.get("media_type") == "image":
        if images and isinstance(images[0], dict):
            return ("image", 1, images[0])
        return None
    if request.get("first_frame") is not None and images:
        return ("image", 1, images[0])
    if request.get("last_frame") is not None and images:
        return ("image", len(images), images[-1])
    for item in request.get("referenceOrder") or request.get("reference_order") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").strip().lower()
        try:
            idx = int(item.get("index"))
        except (TypeError, ValueError):
            continue
        if kind == "image" and 1 <= idx <= len(images):
            return ("image", idx, images[idx - 1])
        if kind == "video" and 1 <= idx <= len(videos):
            return ("video", idx, videos[idx - 1])
    if images and isinstance(images[0], dict):
        return ("image", 1, images[0])
    if videos and isinstance(videos[0], dict):
        return ("video", 1, videos[0])
    return None


def apply_resolved_ratio(
    request: dict[str, Any],
    chosen_ratio: str | None,
    *,
    source_kind: str,
    source_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if request.get("requested_ratio") != "auto" or request.get("resolution") == "custom":
        return request
    parsed = parse_ratio(chosen_ratio)
    if parsed is not None:
        ratio_value = parsed[0] / parsed[1]
        if not 0.2 <= ratio_value <= 5.0:
            parsed = None
    fallback = str(request.get("fallback_ratio") or ("1:1" if request.get("media_type") == "image" else "16:9"))
    if parsed is None:
        parsed = parse_ratio(fallback) or (1, 1)
        source_kind = "default"
    area, min_dim, max_dim, step = _target_area_and_limits(request)
    width, height = dimensions_for_aspect(parsed[0], parsed[1], area, min_dim=min_dim, max_dim=max_dim, step=step)
    ratio = format_resolved_ratio(parsed[0], parsed[1], width, height)
    request["width"] = width
    request["height"] = height
    request["ratio"] = ratio
    request["ratio_resolved"] = True
    request["auto_ratio_source"] = {"kind": source_kind, "ratio": ratio, **(source_meta or {})}
    return request


async def resolve_auto_ratio_from_media(request: dict[str, Any], task_dir: Path) -> dict[str, Any]:
    if request.get("requested_ratio") != "auto" or request.get("resolution") == "custom" or request.get("ratio_resolved"):
        return request
    primary = _primary_visual_entry(request)
    if primary is not None:
        kind, index, entry = primary
        path = task_input_path(task_dir, entry)
        dims: tuple[int, int] | None = None
        if kind == "image":
            dims = await asyncio.to_thread(image_display_dimensions, path)
        elif kind == "video":
            cached_meta = request.get("input_video_meta") if index == 1 else None
            if (
                isinstance(cached_meta, dict)
                and isinstance(cached_meta.get("width"), int)
                and isinstance(cached_meta.get("height"), int)
                and cached_meta["width"] > 0
                and cached_meta["height"] > 0
            ):
                dims = (cached_meta["width"], cached_meta["height"])
            else:
                dims = await video_display_dimensions(path)
        if dims is not None and dims[0] > 0 and dims[1] > 0:
            src_w, src_h = dims
            area, min_dim, max_dim, step = _target_area_and_limits(request)
            width, height = dimensions_for_aspect(src_w, src_h, area, min_dim=min_dim, max_dim=max_dim, step=step)
            ratio = format_resolved_ratio(src_w, src_h, width, height)
            request["width"] = width
            request["height"] = height
            request["ratio"] = ratio
            request["ratio_resolved"] = True
            request["auto_ratio_source"] = {
                "kind": kind,
                "index": index,
                "width": src_w,
                "height": src_h,
                "ratio": ratio,
            }
            return request
    # No visual input (or video dimensions could not be probed).
    # In direct mode resolve immediately to the model's concrete fallback ratio;
    # in Context IR mode let IR decide from the text prompt (with fallback).
    if not request.get("context_ir_enabled"):
        return apply_resolved_ratio(request, None, source_kind="default")
    return request

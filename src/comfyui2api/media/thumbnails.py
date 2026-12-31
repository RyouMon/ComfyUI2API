"""Small, read-only previews of saved image and video outputs."""

from __future__ import annotations

import hashlib
import io
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

THUMBNAIL_SIZE = 160
CHAT_PREVIEW_SIZES = {"attachment": 384, "result": 1024}


def media_digest(path: Path) -> str:
    """Identify older chat files only when the browser needs their previews."""
    stat = path.stat()
    return _file_digest(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=2048)
def _file_digest(path: Path, mtime_ns: int, size: int) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def chat_preview(path: Path, variant: str, video: bool = False) -> bytes:
    stat = path.stat()
    return _render_preview(path, CHAT_PREVIEW_SIZES[variant], video, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=64)
def _render_preview(path: Path, side: int, video: bool, mtime_ns: int, size: int) -> bytes:
    """Fit the whole image, retaining transparency and discarding workflow metadata."""
    if video:
        return _video_frame(path, f"scale={side}:{side}:force_original_aspect_ratio=decrease,setsar=1")
    with Image.open(path, formats=("JPEG", "PNG", "WEBP", "GIF", "BMP", "AVIF")) as image:
        image.thumbnail((side, side), Image.Resampling.LANCZOS)
        preview = ImageOps.exif_transpose(image)
        buffer = io.BytesIO()
        preview.save(buffer, "WEBP", quality=84, method=2)
        return buffer.getvalue()


def output_thumbnail(path: Path, kind: str) -> bytes:
    stat = path.stat()
    return _render_thumbnail(path, kind, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=256)
def _render_thumbnail(path: Path, kind: str, mtime_ns: int, size: int) -> bytes:
    """The source timestamp and size invalidate cached frames if a file is replaced."""
    side = THUMBNAIL_SIZE
    if kind == "image":
        with Image.open(path) as image:
            tile = ImageOps.fit(
                ImageOps.exif_transpose(image),
                (side, side),
                method=Image.Resampling.LANCZOS,
            )
            rgba = tile.convert("RGBA")
            preview = Image.new("RGB", tile.size, "white")
            preview.paste(rgba, mask=rgba.getchannel("A"))
            buffer = io.BytesIO()
            preview.save(buffer, "JPEG", quality=80)
            return buffer.getvalue()

    return _video_frame(path, f"crop='min(iw,ih)':'min(iw,ih)',scale={side}:{side},setsar=1")


def _video_frame(path: Path, filters: str) -> bytes:
    # Decode only the first video frame, including for browsers without its codec.
    frame = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-threads",
            "1",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov,matroska,webm,avi,gif",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-frames:v",
            "1",
            "-vf",
            filters,
            "-threads",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "-q:v",
            "5",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout
    if not frame:
        raise ValueError("视频没有可预览的画面")
    return frame

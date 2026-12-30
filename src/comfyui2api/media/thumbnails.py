"""Small, read-only previews of saved image and video outputs."""

from __future__ import annotations

import io
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

THUMBNAIL_SIZE = 160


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
            f"crop='min(iw,ih)':'min(iw,ih)',scale={side}:{side},setsar=1",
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

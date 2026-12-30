from __future__ import annotations

import io
import json

from PIL import Image, PngImagePlugin


def png_with_metadata(**fields):
    tags = PngImagePlugin.PngInfo()
    for key, value in fields.items():
        tags.add_text(key, json.dumps(value, ensure_ascii=False))
    buf = io.BytesIO()
    Image.new("RGBA", (32, 32), "teal").save(buf, format="PNG", pnginfo=tags)
    return buf.getvalue()

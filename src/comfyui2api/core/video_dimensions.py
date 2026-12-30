"""Interpret display geometry consistently for ffprobe metadata and workflow sizing."""


def _stream_rotation(stream: dict) -> int:
    rotation = 0
    tags = stream.get("tags") or {}
    if tags.get("rotate") not in (None, ""):
        rotation = int(round(float(tags["rotate"])))
    else:
        for item in stream.get("side_data_list") or []:
            if isinstance(item, dict) and item.get("rotation") not in (None, ""):
                rotation = int(round(float(item["rotation"])))
                break
    return rotation


def stream_dimensions(stream: dict) -> tuple[int, int] | None:
    try:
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
        rotation = _stream_rotation(stream)
        if abs(rotation) % 180 == 90:
            width, height = height, width
        return max(1, int(round(width))), max(1, int(round(height)))
    except (ValueError, TypeError, KeyError, ZeroDivisionError):
        return None

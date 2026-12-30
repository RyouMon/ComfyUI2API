"""Keep the generating workflow with each downloaded ComfyUI image."""

import io
import json

from PIL import Image, PngImagePlugin

from comfyui2api.clients.comfyui import ComfyUIError


def _exif_fields(image: Image.Image) -> dict:
    # ComfyUI WebP stores key:JSON in EXIF ASCII values. The workflow tag
    # varies when the upstream includes other extra_pnginfo entries.
    fields = {}
    for value in image.getexif().values():
        if isinstance(value, str):
            key, sep, text = value.partition(":")
            if sep and key.lower() in ("prompt", "workflow"):
                fields[key.lower()] = text
    return fields


def _workflow_fields(image: Image.Image) -> dict[str, str]:
    if image.format == "PNG":
        fields = {key: image.info.get(key) for key in ("prompt", "workflow")}
    else:
        fields = _exif_fields(image)

    result = {}
    for key, text in fields.items():
        if isinstance(text, str):
            try:
                # EXIF ASCII and native ComfyUI PNG tEXt can both carry
                # Unicode prompts losslessly as JSON escapes.
                result[key] = json.dumps(
                    json.loads(text), ensure_ascii=True, separators=(",", ":")
                )
            except ValueError:
                continue
    return result


def _workflow_metadata(fields: dict, target: str) -> dict:
    options = {}
    if target == "PNG":
        pnginfo = PngImagePlugin.PngInfo()
        for key, text in fields.items():
            pnginfo.add_text(key, text)
        options["pnginfo"] = pnginfo
    elif fields:
        exif = Image.Exif()
        for key, tag in (("prompt", 0x0110), ("workflow", 0x010F)):
            if key in fields:
                exif[tag] = f"{key}:{fields[key]}"
        raw_exif = exif.tobytes()
        # JPEG APP1 has a 64 KiB limit. Oversize graphs must not prevent
        # JPEG delivery. PNG and WebP can carry larger graphs.
        if target != "JPEG" or len(raw_exif) <= 65533:
            options["exif"] = raw_exif
    return options


def prepare_image_output(
    data: bytes, output_format: str, expected_size: tuple[int, int]
) -> bytes:
    target = output_format.upper()
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        if image.size != expected_size:
            raise ComfyUIError(
                f"图片实际尺寸 {image.size} 与请求 {expected_size} 不一致",
                "OUTPUT_DIMENSION_MISMATCH",
            )
        if image.format == target:
            return data

        fields = _workflow_fields(image)
        options = _workflow_metadata(fields, target)

        dest = io.BytesIO()
        if target == "JPEG":
            with image.convert("RGB") as rgb:
                rgb.save(dest, format=target, **options)
        else:
            image.save(dest, format=target, **options)
        return dest.getvalue()

"""Render a self-contained provider with literal metadata for Toonflow's importer."""

import json
import re

from comfyui2api.core.resources import ASSETS
from comfyui2api.workflows.model_catalog import public_model
from comfyui2api.workflows.variants import variants


def _set_image_modes(item: dict, caps: dict) -> None:
    item["mode"] = (["text"] if "text" in caps["modes"] else []) + (
        ["singleImage"] + (["multiReference"] if caps["max_images"] > 1 else [])
        if "reference" in caps["modes"]
        else []
    )
    item["imageSizes"] = caps["resolutions"]


def _set_video_modes(item: dict, caps: dict) -> None:
    mapping = {
        "text": "text",
        "first_frame": "endFrameOptional",
        "last_frame": "startFrameOptional",
        "first_last_frame": "startEndRequired",
        "reference": ["imageReference:9", "videoReference:3", "audioReference:3"],
    }
    item["mode"] = [mapping[m] for m in caps["modes"] if m in mapping]
    item["audio"] = caps["audio"]["default"] or caps["audio"]["toggle"]
    d = caps["duration"]
    item["durationResolutionMap"] = [
        {
            "duration": list(range(d["min"], d["max"] + 1, d["step"])),
            "resolution": caps["resolutions"],
        }
    ]


def render_toonflow(admin, settings):
    text = (ASSETS / "mediaGateway.ts").read_text(encoding="utf-8")
    models, images, videos, limits, defaults = [], [], [], {}, {}
    for profile, option in variants(admin):
        model = public_model(profile, settings, option)
        mid, caps = model["id"], model["capabilities"]
        item = {
            "id": mid,
            "label": model["name"],
            "type": model["type"],
            "imageRatios": caps["ratios"],
        }
        if model["type"] == "image":
            _set_image_modes(item, caps)
            images.extend([mid, profile["id"]])
            for key in (mid, profile["id"]):
                limits[key] = caps["max_images"]
                defaults[key] = caps["defaults"]["resolution"]
        else:
            _set_video_modes(item, caps)
            videos.extend([mid, profile["id"]])
        models.append(item)

    def dump(value):
        return json.dumps(value, ensure_ascii=False)

    text = re.sub(
        r"const MODEL_IDS = .*?;",
        lambda _: "const MODEL_IDS = " + dump(list(dict.fromkeys(videos))) + ";",
        text,
        count=1,
    )
    text = re.sub(
        r"const IMAGE_MODEL_IDS = .*?;",
        lambda _: "const IMAGE_MODEL_IDS = " + dump(list(dict.fromkeys(images))) + ";",
        text,
        count=1,
    )
    text = text.replace(
        'const maximum = request.model === "minimax-h3-image" ? 16 : request.model === "qwen-image-2.1" ? 10 : 0;',
        "const maximum = ("
        + dump(limits)
        + " as Record<string,number>)[request.model] ?? 0;",
    )
    text = text.replace(
        '(request.model==="minimax-h3-image"?"4MP":"0.25MP")',
        "(" + dump(defaults) + " as Record<string,string>)[request.model]",
    )
    start, end = text.index("  models: ["), text.index("  async generateImage(")
    text = (
        text[:start]
        + "  models: "
        + json.dumps(models, ensure_ascii=False, indent=2)
        + ",\n"
        + text[end:]
    )
    return text.replace(
        "支持四种图片模型和三种 H3 视频配置",
        "模型列表来自本次导出的平台配置，每个 IR LLM 对应一个 API 模型",
    )

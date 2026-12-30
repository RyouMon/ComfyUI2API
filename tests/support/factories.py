import base64
import io

from PIL import Image

from comfyui2api.clients.comfyui import ComfyOutput

_image = io.BytesIO()
Image.new("RGB", (64, 64), "teal").save(_image, format="PNG")
PNG_BYTES = _image.getvalue()


def body(**patch):
    return {
        "model": "test-image",
        "prompt": "a blue vase",
        "resolution": "custom",
        "width": 64,
        "height": 64,
        **patch,
    }


def png_data_url(width: int, height: int, color: str = "royalblue") -> str:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


PNG = ComfyOutput("result.png", "", "output", "image/png", PNG_BYTES)
MAX_SEED = 2**53 - 1


def image_request(**overrides):
    return {
        "media_type": "image",
        "model": "fixture",
        "prompt": "blue vase",
        "seed": MAX_SEED,
        "width": 64,
        "height": 64,
        "output_node_id": "2",
        "workflow_api_json": {
            "1": {
                "class_type": "MiniMaxH3ImageConditioning",
                "inputs": {"prompt": "", "seed": 0, "images.image_0": None},
            },
            "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
        },
        "workflow_input_bindings": [
            {"key": key, "node_id": "1", "field": field}
            for key, field in (
                ("prompt", "prompt"),
                ("seed", "seed"),
                ("images", "images.image_0"),
            )
        ],
        **overrides,
    }


def setup_ir(app):
    admin = app.state.admin
    for pid in ("cloud", "local-test"):
        admin.upsert(
            "llm_providers",
            {
                "id": pid,
                "name": pid,
                "model": "test-llm",
                "base_url": "http://unused",
                "enabled": True,
            },
        )
    admin.upsert(
        "model_guides",
        {
            "id": "guide",
            "name": "Guide",
            "system_prompt": "Describe the image",
            "enabled": True,
        },
    )
    profile = admin.get("video_models", "test-image")
    return admin.upsert(
        "video_models",
        {
            "context_ir_enabled": True,
            "ir_provider_ids": ["cloud", "local-test"],
            "config_json": {**profile["config_json"], "guide_id": "guide"},
        },
        "test-image",
    )

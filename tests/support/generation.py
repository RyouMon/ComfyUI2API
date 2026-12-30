from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from comfyui2api.main import create_app
from tests.support.fakes.comfyui import DynamicComfyBackend
from tests.support.settings import make_settings


def exif_rotated_jpeg_data_url(
    raw_width: int, raw_height: int, orientation: int = 6
) -> str:
    buf = io.BytesIO()
    img = Image.new("RGB", (raw_width, raw_height), "seagreen")
    exif = Image.Exif()
    exif[274] = orientation
    img.save(buf, format="JPEG", exif=exif)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


class FakeLLMRouter:
    def __init__(self) -> None:
        self.vision_calls: list[dict] = []
        self.ir_calls: list[dict] = []
        self.vision_description_seq: list[str] = []
        self.ir_ratio: str | None = None
        self.fail_vision_on: int | None = None

    async def complete(
        self, provider, messages, *, max_tokens=None, response_format=None
    ):
        is_vision = any(
            isinstance(msg.get("content"), list)
            and any(
                isinstance(part, dict) and part.get("type") == "image_url"
                for part in msg["content"]
            )
            for msg in messages
        )
        if is_vision:
            self.vision_calls.append({"provider": dict(provider), "messages": messages})
            if self.fail_vision_on == len(self.vision_calls):
                raise RuntimeError("vision temporary outage")
            desc = (
                self.vision_description_seq[len(self.vision_calls) - 1]
                if len(self.vision_calls) <= len(self.vision_description_seq)
                else f"视觉观察 #{len(self.vision_calls)}"
            )
            return json.dumps(
                {"description": desc, "uncertainties": []}, ensure_ascii=False
            )
        self.ir_calls.append({"provider": dict(provider), "messages": messages})
        user_content = messages[-1]["content"]
        payload = {
            "prompt": f"rewritten prompt #{len(self.ir_calls)}",
            "workflow_id": "default",
            "references": [],
            "notes": "ok",
        }
        if self.ir_ratio:
            payload["aspect_ratio"] = self.ir_ratio
        if "mediaUnderstanding" in user_content:
            payload["prompt"] = (
                "Setting: studio.\nSubject: cat.\nAction: blinking.\nCamera: static.\n"
                "Lighting & Color: soft daylight.\nAudio: quiet room tone."
            )
        return json.dumps(payload, ensure_ascii=False)


@pytest.fixture
def env(tmp_path: Path):
    backend = DynamicComfyBackend()
    llm = FakeLLMRouter()

    async def fake_complete(
        self, provider, messages, *, max_tokens=None, response_format=None
    ):
        self.last_response_metadata = {"usage": {"total_tokens": 42}}
        return await llm.complete(
            provider, messages, max_tokens=max_tokens, response_format=response_format
        )

    with patch(
        "comfyui2api.clients.llm.OpenAICompatibleClient.complete", new=fake_complete
    ):
        app = create_app(make_settings(tmp_path), httpx.MockTransport(backend))
        with TestClient(app) as client:
            admin = app.state.admin
            admin.upsert(
                "comfyui_instances",
                {
                    "id": "inst-main",
                    "name": "主 ComfyUI",
                    "base_url": "http://mock-comfy-v1",
                    "enabled": True,
                },
            )
            admin.upsert(
                "llm_providers",
                {
                    "id": "prov-vision",
                    "name": "Vision Provider",
                    "kind": "local",
                    "base_url": "http://mock-llm/v1",
                    "model": "vision-v1",
                    "models": [
                        {"model": "vision-v1", "name": "Vision V1"},
                        {"model": "vision-v2", "name": "Vision V2"},
                    ],
                    "enabled": True,
                },
            )
            admin.upsert(
                "model_guides",
                {
                    "id": "test-image-guide",
                    "name": "Test Image Guide",
                    "system_prompt": "Optimize image prompt.",
                    "skills_json": [
                        {
                            "id": "img-any",
                            "name": "Image",
                            "content": "Write clean prompt.",
                            "modes": ["text", "reference"],
                            "enabled": True,
                        }
                    ],
                    "enabled": True,
                },
            )
            image_graph = {
                "1": {
                    "class_type": "MiniMaxH3ImageConditioning",
                    "inputs": {
                        "width": 1024,
                        "height": 1024,
                        "prompt": "",
                        "seed": 0,
                        "images.image_0": None,
                    },
                },
                "2": {
                    "class_type": "SaveImage",
                    "inputs": {"images": ["1", 0], "filename_prefix": "test"},
                },
            }
            admin.upsert(
                "video_models",
                {
                    "id": "img-edit-ir",
                    "name": "Image Edit IR",
                    "enabled": True,
                    "context_ir_enabled": True,
                    "ir_provider_id": "prov-vision",
                    "ir_provider_ids": ["prov-vision"],
                    "comfyui_instance_id": "inst-main",
                    "config_json": {
                        "media_type": "image",
                        "guide_id": "test-image-guide",
                        "generation": {
                            "modes": ["text", "reference"],
                            "ratios": ["1:1", "16:9", "9:16", "4:3", "3:4"],
                            "resolutions": ["1MP", "custom"],
                            "max_images": 4,
                            "max_outputs": 4,
                            "custom_dimensions": {"min": 512, "max": 4096, "step": 16},
                            "defaults": {
                                "mode": "text",
                                "ratio": "1:1",
                                "resolution": "1MP",
                                "output_format": "png",
                            },
                        },
                    },
                    "workflows": [
                        {
                            "id": "default",
                            "name": "default",
                            "api_json": image_graph,
                            "comfyui_instance_id": "inst-main",
                            "output_node_id": "2",
                            "input_bindings": [
                                {"key": "seed", "node_id": "1", "field": "seed"},
                                {"key": "prompt", "node_id": "1", "field": "prompt"},
                                {"key": "width", "node_id": "1", "field": "width"},
                                {"key": "height", "node_id": "1", "field": "height"},
                                {
                                    "key": "images",
                                    "node_id": "1",
                                    "field": "images.image_0",
                                },
                            ],
                            "enabled": True,
                        }
                    ],
                },
            )
            yield client, backend, llm, app

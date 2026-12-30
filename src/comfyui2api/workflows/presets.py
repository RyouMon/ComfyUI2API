"""Built-in reusable model presets for quick setup in the Admin Model Editor."""

from __future__ import annotations

import json
from typing import Any

from comfyui2api.core.resources import ASSETS
from comfyui2api.workflows.builder import _default_bindings_for_graph

WORKFLOWS_DIR = ASSETS / "workflows"

DEFAULT_UPSCALE_2K_PROMPT = (
    "<Video 1> is the exact reference video. Faithfully upscale and refine <Video 1> "
    "to ultra-crisp 2K resolution while strictly preserving 100% of its original art style, "
    "linework, shading, character identity, framing, motion, colors, and any visible text or logos. "
    "Do not alter faces, text, or introduce realism drift."
)


def _load_workflow_asset(filename: str) -> dict[str, Any]:
    path = WORKFLOWS_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


def open_h3_regenerate_2k_preset() -> dict[str, Any]:
    graph = _load_workflow_asset("open-h3-regenerate-2k-api.json")
    bindings = _default_bindings_for_graph(graph)
    return {
        "preset_id": "open-h3-regenerate-2k",
        "label": "Open-H3-Regenerate-2K · 视频超分 2K",
        "summary": "基于 ComfyUI-Open-H3-Regenerate-2K 的独立视频 2K 潜空间超分模板（默认 2 步保真 + 超过 5 秒自动重叠分片羽化合并 + 原音频无损直通）。",
        "model": {
            "id": "minimax-h3-upscale-2k",
            "name": "MiniMax H3 · 超分 2K",
            "description": "将已有视频（支持任意 MP4/MOV/WebM，最长 60 秒；超过 5 秒自动按 0.5 秒重叠分片超分并羽化合并）编码进潜空间并重建超分至 2K，默认保留原始画风、角色特征、文字细节与完整原始音轨。",
            "enabled": True,
            "context_ir_enabled": True,
            "ir_provider_ids": [],
            "config_json": {
                "media_type": "video",
                "role": "video_upscale",
                "guide_id": "minimax-h3",
                "default_context_ir": False,
                "auto_chunk": True,
                "chunk_duration": 5,
                "chunk_overlap": 0.5,
                "max_input_duration": 60,
                "ensure_audio_track": True,
                "default_prompt": DEFAULT_UPSCALE_2K_PROMPT,
                "generation": {
                    "modes": ["reference"],
                    "ratios": [
                        "auto",
                        "16:9",
                        "9:16",
                        "4:3",
                        "3:4",
                        "1:1",
                        "2:3",
                        "3:2",
                        "21:9",
                    ],
                    "resolutions": ["1080P", "2K", "custom"],
                    "duration": {"min": 1, "max": 6, "step": 1},
                    "max_images": 0,
                    "max_videos": 1,
                    "max_audios": 0,
                    "defaults": {
                        "mode": "reference",
                        "ratio": "auto",
                        "resolution": "2K",
                        "duration": 5,
                    },
                },
                "parameters_schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "steps": {
                            "type": "string",
                            "enum": ["2", "3"],
                            "default": "2",
                            "description": "采样步数：2 步更忠实原画风与文字（默认）；3 步细节重建更强（适合写实视频）",
                        },
                        "sharp_curve": {
                            "type": "boolean",
                            "default": False,
                            "description": "高锐度分支：写实纹理更锐利；动漫/二次元建议保持关闭",
                        },
                        "strength": {
                            "type": "number",
                            "minimum": 0.0,
                            "maximum": 2.0,
                            "default": 1.0,
                            "description": "Regenerate 2K LoRA 强度（默认 1.0）",
                        },
                    },
                },
            },
            "workflows": [
                {
                    "id": "open-h3-regenerate-2k",
                    "name": "Open-H3-Regenerate-2K (2K 潜空间超分)",
                    "api_json": json.dumps(graph, ensure_ascii=False, indent=2),
                    "input_bindings": [
                        {**binding, "label": binding["key"]} for binding in bindings
                    ],
                    "comfyui_instance_id": None,
                    "output_node_id": "42",
                    "enabled": True,
                }
            ],
        },
    }


def model_presets() -> list[dict[str, Any]]:
    return [open_h3_regenerate_2k_preset()]

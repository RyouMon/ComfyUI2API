from __future__ import annotations

import json
from types import SimpleNamespace

from tests.support.settings import ROOT

FIXTURES = ROOT / "tests" / "fixtures" / "ui_workflow"


def _fixture(filename: str) -> dict:
    return json.loads((FIXTURES / filename).read_text(encoding="utf-8"))


def _assert_workflow(actual: dict, expected: dict) -> None:
    # Preserve serialization order and distinguish False, 0 and 0.0.
    assert json.dumps(actual, ensure_ascii=False, indent=2) == json.dumps(
        expected,
        ensure_ascii=False,
        indent=2,
    )


def _settings():
    return SimpleNamespace(
        comfyui_base_url="http://mock-comfy",
        comfyui_bearer_token="",
        comfyui_timeout_seconds=5.0,
        task_timeout_seconds=2.0,
        poll_seconds=0.001,
    )


def _sample_object_info() -> dict:
    return {
        "RandomNoise": {
            "input": {
                "required": {
                    "noise_seed": [
                        "INT",
                        {"default": 0, "control_after_generate": True},
                    ]
                }
            },
            "input_order": {"required": ["noise_seed"]},
            "output": ["NOISE"],
            "output_name": ["NOISE"],
        },
        "CustomCombo": {
            "input": {"required": {"choice": ["COMBO", {"options": ["A", "B"]}]}},
            "input_order": {"required": ["choice"]},
            "output": ["STRING", "INT"],
            "output_name": ["STRING", "INDEX"],
        },
        "BasicScheduler": {
            "input": {
                "required": {
                    "model": ["MODEL"],
                    "scheduler": [["simple", "normal"], {"default": "simple"}],
                    "steps": ["INT", {"default": 20}],
                    "denoise": ["FLOAT", {"default": 1.0}],
                }
            },
            "input_order": {"required": ["model", "scheduler", "steps", "denoise"]},
            "output": ["SIGMAS"],
            "output_name": ["SIGMAS"],
        },
        "SaveVideo": {
            "input": {
                "required": {
                    "video": ["VIDEO"],
                    "filename_prefix": ["STRING", {"default": "video/ComfyUI"}],
                    "format": [
                        "COMFY_DYNAMICCOMBO_V3",
                        {
                            "options": [
                                {
                                    "key": "mp4",
                                    "inputs": {
                                        "required": {
                                            "codec": [
                                                "COMFY_DYNAMICCOMBO_V3",
                                                {
                                                    "options": [
                                                        {
                                                            "key": "h264",
                                                            "inputs": {
                                                                "optional": {
                                                                    "encoding": [
                                                                        "COMFY_DYNAMICCOMBO_V3",
                                                                        {
                                                                            "options": [
                                                                                {
                                                                                    "key": "auto",
                                                                                    "inputs": {},
                                                                                }
                                                                            ]
                                                                        },
                                                                    ]
                                                                }
                                                            },
                                                        }
                                                    ]
                                                },
                                            ]
                                        }
                                    },
                                }
                            ]
                        },
                    ],
                },
                "optional": {
                    "codec": [
                        "COMFY_DYNAMICCOMBO_V3",
                        {"options": [{"key": "auto", "inputs": {}}]},
                    ],
                },
            },
            "input_order": {
                "required": ["video", "filename_prefix", "format"],
                "optional": ["codec"],
            },
            "output": ["VIDEO"],
            "output_name": ["video"],
        },
    }

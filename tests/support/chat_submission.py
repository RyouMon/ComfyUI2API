from __future__ import annotations


def _seed_image_model(app) -> None:
    graph = {
        "1": {
            "class_type": "EmptyImage",
            "inputs": {"width": 64, "height": 64, "prompt": "", "seed": 0},
        },
        "2": {
            "class_type": "SaveImage",
            "inputs": {"images": ["1", 0], "filename_prefix": "test"},
        },
    }
    app.state.admin.upsert(
        "video_models",
        {
            "id": "test-image",
            "name": "Test image",
            "enabled": True,
            "context_ir_enabled": False,
            "config_json": {
                "media_type": "image",
                "generation": {
                    "modes": ["text", "reference"],
                    "max_images": 4,
                    "resolutions": ["custom"],
                    "custom_dimensions": {"min": 16, "max": 1024, "step": 16},
                    "defaults": {
                        "mode": "text",
                        "resolution": "custom",
                        "ratio": "1:1",
                    },
                },
            },
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "api_json": graph,
                    "comfyui_url": "http://mock-comfy",
                    "output_node_id": "2",
                    "input_bindings": [
                        {"key": "seed", "node_id": "1", "field": "seed"},
                        {"key": "prompt", "node_id": "1", "field": "prompt"},
                        {"key": "width", "node_id": "1", "field": "width"},
                        {"key": "height", "node_id": "1", "field": "height"},
                    ],
                    "enabled": True,
                }
            ],
        },
    )

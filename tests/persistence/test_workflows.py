from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from comfyui2api.services.admin import AdminStore
from tests.support.settings import make_settings


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_should_validate_bindings_and_output_when_pasting_api_graph(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            admin = AdminStore(settings.db_path)
            admin.open()
            try:
                graph = {
                    "1": {"class_type": "PromptNode", "inputs": {"text": ""}},
                    "2": {
                        "class_type": "SaveVideo",
                        "inputs": {"filename_prefix": "media-gateway"},
                    },
                }
                saved = admin.upsert(
                    "video_models",
                    {
                        "name": "粘贴 JSON",
                        "description": "api json",
                        "context_ir_enabled": False,
                        "enabled": True,
                        "workflows": [
                            {
                                "id": "pasted",
                                "name": "粘贴图",
                                "api_json": json.dumps(graph),
                                "input_bindings": [
                                    {
                                        "key": "prompt",
                                        "label": "提示词",
                                        "node_id": "1",
                                        "field": "text",
                                    }
                                ],
                                "output_node_id": "2",
                                "comfyui_url": "http://mock-comfy",
                                "enabled": True,
                            }
                        ],
                    },
                    "pasted-json",
                )
                self.assertEqual(json.loads(saved["workflows"][0]["api_json"]), graph)
                self.assertEqual(
                    saved["workflows"][0]["input_bindings"][0]["node_id"], "1"
                )
                self.assertEqual(saved["workflows"][0]["output_node_id"], "2")
                with self.assertRaisesRegex(ValueError, "输入字段不存在"):
                    admin.upsert(
                        "video_models",
                        {
                            "workflows": [
                                {
                                    "id": "pasted",
                                    "api_json": json.dumps(graph),
                                    "input_bindings": [
                                        {
                                            "key": "prompt",
                                            "node_id": "1",
                                            "field": "missing",
                                        }
                                    ],
                                    "output_node_id": "2",
                                    "enabled": True,
                                }
                            ]
                        },
                        "pasted-json",
                    )
            finally:
                admin.close()

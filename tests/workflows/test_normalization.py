from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from comfyui2api.services.admin import AdminStore
from comfyui2api.workflows.normalization import VideoRequest, normalize_video_request
from tests.support.settings import TEMPLATE, make_settings


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_should_select_valid_workflows_when_ir_configuration_changes(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            admin = AdminStore(settings.db_path)
            admin.open()
            try:
                admin.connection.execute(
                    "UPDATE llm_providers SET kind = 'openai_compatible' WHERE id = ?",
                    ("local-huihui-qwen38-q6",),
                )
                admin.connection.commit()
                admin.seed_defaults(settings)
                local_provider = admin.get_with_secrets(
                    "llm_providers", "local-huihui-qwen38-q6"
                )
                self.assertEqual(local_provider["kind"], "local")

                workflows = [
                    {
                        "id": "local-workflow",
                        "name": "本地图",
                        "path": str(TEMPLATE),
                        "comfyui_url": "http://local-comfy",
                        "output_node_id": "7",
                        "enabled": True,
                    },
                    {
                        "id": "remote-workflow",
                        "name": "远端图",
                        "path": str(TEMPLATE),
                        "comfyui_url": "http://remote-comfy",
                        "output_node_id": "9",
                        "enabled": True,
                    },
                ]
                base = {
                    "name": "可配置 H3",
                    "description": "workflow cardinality test",
                    "workflows_json": workflows,
                    "context_ir_enabled": False,
                    "enabled": True,
                }
                with self.assertRaisesRegex(
                    ValueError, "关闭 Context IR 的生成模型只能配置一个"
                ):
                    admin.upsert("video_models", base, "workflow-cardinality")

                admin.migrate_guides()
                saved = admin.upsert(
                    "video_models",
                    {
                        **base,
                        "context_ir_enabled": True,
                        "ir_provider_id": "local-huihui-qwen38-q6",
                        "config_json": {"guide_id": "minimax-h3"},
                    },
                    "workflow-cardinality",
                )
                self.assertEqual(
                    [item["id"] for item in saved["workflows"]],
                    ["local-workflow", "remote-workflow"],
                )
                profile = admin.get_with_secrets("video_models", "workflow-cardinality")
                self.assertIsNotNone(profile)
                normalized = normalize_video_request(
                    VideoRequest(
                        model="workflow-cardinality",
                        prompt="  <Video 1> 保持原始 H3 提示词  ",
                        duration=15,
                        mode="text",
                        workflowId="remote-workflow",
                    ),
                    settings,
                    profile,
                )
                self.assertEqual(normalized["prompt"], "<Video 1> 保持原始 H3 提示词")
                self.assertEqual(normalized["workflow_id"], "remote-workflow")
                self.assertEqual(normalized["workflow_template_path"], str(TEMPLATE))
                self.assertEqual(normalized["comfyui_url"], "http://remote-comfy")
            finally:
                admin.close()

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from comfyui2api.clients.llm import LLMError
from comfyui2api.prompting.context_ir import run_context_ir
from comfyui2api.prompting.guides import presets as guide_presets
from comfyui2api.prompting.skills.official import (
    REF_FIELDS,
)
from comfyui2api.services.admin import AdminStore
from tests.support.settings import make_settings


class ContextIROfficialRepairTests(unittest.IsolatedAsyncioTestCase):
    def _setup_env(self, root: Path):
        settings = make_settings(root)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        admin = AdminStore(settings.db_path)
        admin.open()
        admin.seed_defaults(settings)
        admin.upsert(
            "llm_providers",
            {
                "id": "test-local",
                "name": "Test Local",
                "kind": "local",
                "base_url": "http://mock-llm/v1",
                "model": "qwen4-35b-a3b",
                "enabled": 1,
                "config_json": {},
            },
        )
        h3_guide = next(g for g in guide_presets() if g["id"] == "minimax-h3")
        admin.upsert("model_guides", h3_guide)
        seeded = admin.get_with_secrets("video_models", "minimaxh3-context-ir")
        assert seeded is not None
        model = {
            **seeded,
            "ir_provider_id": "test-local",
            "ir_model": "qwen4-35b-a3b",
            "config_json": {
                **(seeded.get("config_json") or {}),
                "guide_id": "minimax-h3",
            },
        }
        normalized = {
            "model": "minimaxh3-context-ir",
            "prompt": "视频编辑，替换人物",
            "mode": "reference",
            "seconds": 5,
            "ratio": "1:1",
            "resolution": "768P",
            "generate_audio": True,
            "images": [],
            "videos": [],
            "audios": [],
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "path": str(settings.workflow_template_path),
                    "api_json": {},
                    "input_bindings": [],
                    "enabled": True,
                }
            ],
        }
        task_dir = root / "task"
        task_dir.mkdir(parents=True, exist_ok=True)
        return settings, admin, model, normalized, task_dir

    async def test_should_build_canonical_prompt_when_receiving_structured_sections(
        self,
    ):
        with tempfile.TemporaryDirectory() as raw:
            settings, admin, model, normalized, task_dir = self._setup_env(Path(raw))
            try:
                captured_messages = []

                async def fake_complete(
                    self_client,
                    provider,
                    messages,
                    *,
                    max_tokens=None,
                    response_format=None,
                ):
                    captured_messages.append(messages)
                    self_client.last_response_metadata = {
                        "model": provider["model"],
                        "finish_reason": "stop",
                    }
                    return json.dumps(
                        {
                            "workflow_id": "default",
                            "prompt_sections": {
                                "subject_definitions": "<Subject 1> is the woman from <Picture 1>.",
                                "summary": "[video editing + reference generation] The target video is an edited version of <Video 1>.",
                                "retention_analysis": "<Subject 1> (appears in [Shot 1]): fully_preserved - retained.",
                                "detailed_description": "Cinematic anime style.\n[Shot 1] <Subject 1> smiles warmly inside the car.",
                                "overall_soundscape": "Low car cabin hum.",
                                "non_diegetic_music": "N/A",
                            },
                            "references": [],
                            "notes": "structured output",
                        }
                    )

                with patch(
                    "comfyui2api.prompting.context_ir.OpenAICompatibleClient.complete",
                    new=fake_complete,
                ):
                    updated, ir = await run_context_ir(
                        settings=settings,
                        admin=admin,
                        model=model,
                        normalized=normalized,
                        task_dir=task_dir,
                    )

                self.assertEqual(len(captured_messages), 1)
                user_msg = captured_messages[0][1]["content"]
                for field in REF_FIELDS:
                    self.assertIn(field, user_msg)
                self.assertEqual(tuple(ir["prompt_sections"].keys()), REF_FIELDS)
                self.assertIn(
                    "detailed_description:\nCinematic anime style.", updated["prompt"]
                )
                self.assertFalse(ir.get("format_repaired"))
            finally:
                admin.close()

    async def test_should_repair_once_when_detailed_description_is_missing(self):
        with tempfile.TemporaryDirectory() as raw:
            settings, admin, model, normalized, task_dir = self._setup_env(Path(raw))
            try:
                calls = []

                async def fake_complete(
                    self_client,
                    provider,
                    messages,
                    *,
                    max_tokens=None,
                    response_format=None,
                ):
                    calls.append(messages)
                    self_client.last_response_metadata = {
                        "model": provider["model"],
                        "finish_reason": "stop",
                    }
                    if len(calls) == 1:
                        # Simulate qwen4-35b-a3b omitting detailed_description on attempt 1
                        return json.dumps(
                            {
                                "workflow_id": "default",
                                "prompt": (
                                    "subject_definitions:\n<Subject 1> is the anime woman.\n\n"
                                    "summary:\n[video editing + reference generation] The target video is an edited version of <Video 1>.\n\n"
                                    "retention_analysis:\n<Subject 1> (appears in [Shot 1]): fully_preserved - retained.\n\n"
                                    "overall_soundscape:\nLow ambient hum.\n\n"
                                    "non_diegetic_music:\nN/A"
                                ),
                                "references": [],
                                "notes": "first pass",
                            }
                        )
                    # Repair pass only supplies the missing section
                    return json.dumps(
                        {
                            "prompt_sections": {
                                "detailed_description": "Soft dimly lit anime style.\n[Shot 1] <Subject 1> rests her hand gently on the companion's cheek inside the car."
                            }
                        }
                    )

                with patch(
                    "comfyui2api.prompting.context_ir.OpenAICompatibleClient.complete",
                    new=fake_complete,
                ):
                    updated, ir = await run_context_ir(
                        settings=settings,
                        admin=admin,
                        model=model,
                        normalized=normalized,
                        task_dir=task_dir,
                    )

                self.assertEqual(len(calls), 2)
                # Second call explicitly asked to fill detailed_description
                self.assertIn("detailed_description", calls[1][-1]["content"])
                self.assertTrue(ir.get("format_repaired"))
                self.assertEqual(tuple(ir["prompt_sections"].keys()), REF_FIELDS)
                self.assertIn("rests her hand gently", updated["prompt"])
                trace = json.loads(
                    (task_dir / "ir_trace.json").read_text(encoding="utf-8")
                )
                self.assertEqual(trace["format_repair"]["status"], "completed")
                self.assertEqual(
                    trace["format_repair"]["repaired_fields"], ["detailed_description"]
                )
            finally:
                admin.close()

    async def test_should_identify_missing_field_when_repair_is_incomplete(self):
        with tempfile.TemporaryDirectory() as raw:
            settings, admin, model, normalized, task_dir = self._setup_env(Path(raw))
            try:
                calls = []

                async def fake_complete(
                    self_client,
                    provider,
                    messages,
                    *,
                    max_tokens=None,
                    response_format=None,
                ):
                    calls.append(messages)
                    self_client.last_response_metadata = {
                        "model": provider["model"],
                        "finish_reason": "stop",
                    }
                    return json.dumps(
                        {
                            "workflow_id": "default",
                            "prompt_sections": {
                                "subject_definitions": "<Subject 1> is the woman.",
                                "summary": "[reference generation] A scene.",
                                "retention_analysis": "<Subject 1>: fully_preserved - retained.",
                                "overall_soundscape": "Quiet room.",
                                "non_diegetic_music": "N/A",
                            },
                        }
                    )

                with patch(
                    "comfyui2api.prompting.context_ir.OpenAICompatibleClient.complete",
                    new=fake_complete,
                ):
                    with self.assertRaises(LLMError) as ctx:
                        await run_context_ir(
                            settings=settings,
                            admin=admin,
                            model=model,
                            normalized=normalized,
                            task_dir=task_dir,
                        )

                self.assertEqual(len(calls), 2)
                self.assertEqual(ctx.exception.code, "IR_PROMPT_FORMAT")
                self.assertIn("detailed_description", str(ctx.exception))
                trace = json.loads(
                    (task_dir / "ir_trace.json").read_text(encoding="utf-8")
                )
                self.assertEqual(trace["format_repair"]["status"], "failed")
                self.assertEqual(
                    trace["format_repair"]["remaining_missing"],
                    ["detailed_description"],
                )
            finally:
                admin.close()

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from media_gateway.admin_store import AdminStore
from media_gateway.context_ir import run_context_ir
from media_gateway.guides import presets as guide_presets
from media_gateway.llm import LLMError
from test_gateway import make_settings
from media_gateway.official_skills import (
    REF_FIELDS,
    SKILL_ID,
    PromptFormatError,
    extract_official_sections,
    format_official_prompt,
    h3_mode,
    manifest,
    prompt_sections,
    read_official,
    skill_bundle,
)


class OfficialH3SkillTests(unittest.TestCase):
    def test_pinned_upstream_files_are_intact(self):
        info = manifest()
        self.assertEqual(info["repository"], "MiniMax-AI/MiniMax-H3")
        self.assertTrue(info["commit"])
        self.assertIn("integrated_multimodal_description", read_official("references/base-en.txt"))
        self.assertIn("subject_definitions", read_official("references/ref-en.txt"))

    def test_mode_selection(self):
        self.assertEqual(h3_mode({"mode": "text", "images": []}), "T2VA")
        self.assertEqual(h3_mode({"mode": "image", "images": [{}]}), "I2VA")
        self.assertEqual(h3_mode({"mode": "image", "images": [{}], "keyframe_role": "last"}), "L2VA")
        self.assertEqual(h3_mode({"mode": "image", "images": [{}, {}]}), "FL2VA")
        self.assertEqual(h3_mode({"mode": "reference", "images": [{}]}), "Ref2VA")

    def test_official_field_order_is_checked(self):
        prompt = (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            "integrated_multimodal_description: [Shot 1] A small action.\n\n"
            "overall_soundscape: Quiet room tone.\n\n"
            "non_diegetic_music: N/A"
        )
        sections = prompt_sections(prompt, "I2VA")
        self.assertEqual(sections["integrated_multimodal_description"], "[Shot 1] A small action.")
        self.assertEqual(sections["keyframe_alignment"].splitlines()[0].startswith("For the target video"), True)
        self.assertEqual(format_official_prompt(sections, "I2VA"), prompt)

    def test_skill_bundle_includes_mode_specific_official_reference(self):
        text, trace = skill_bundle([{
            "id": SKILL_ID, "name": "Official", "content": read_official("SKILL.md"), "enabled": True
        }], {"mode": "reference", "images": [{}], "seconds": 1})
        self.assertIn("references/ref-en.txt", text)
        self.assertEqual(trace[0]["mode"], "Ref2VA")

    def test_tolerant_parsing_handles_leading_spaces_duplicates_markdown_and_reordering(self):
        # Leading space before detailed_description (real production failure) + duplicated retention_analysis
        messy = (
            "```text\n"
            "### Subject Definitions\n"
            "<Subject 1> is the woman in <Picture 1>.\n\n"
            "**retention_analysis:**\n"
            "<Subject 1> (appears in [Shot 1]): fully_preserved - appearance retained.\n\n"
            "retention_analysis:\n"
            "<Subject 1> (appears in [Shot 1]): fully_preserved - appearance retained.\n\n"
            "- **summary**：[reference generation] <Subject 1> walks across a sunlit plaza.\n\n"
            " detailed_description:\n"
            "The target video is in a realistic style.\n"
            "[Shot 1] <Subject 1> walks calmly across the plaza.\n\n"
            "`overall_soundscape`:\n"
            "Soft footsteps and light breeze.\n\n"
            "Non-Diegetic Music:\n"
            "N/A\n"
            "```"
        )
        sections = prompt_sections(messy, "Ref2VA")
        self.assertEqual(tuple(sections.keys()), REF_FIELDS)
        # Duplicate retention_analysis deduplicated cleanly
        self.assertEqual(sections["retention_analysis"].count("fully_preserved"), 1)
        self.assertIn("[Shot 1]", sections["detailed_description"])
        self.assertEqual(sections["non_diegetic_music"], "N/A")

        canonical = format_official_prompt(sections, "Ref2VA")
        self.assertEqual(prompt_sections(canonical, "Ref2VA"), sections)

    def test_missing_or_empty_required_field_raises_diagnostic_error(self):
        missing_body = (
            "subject_definitions:\n<Subject 1> is the woman.\n\n"
            "summary:\n[video editing] Edited video.\n\n"
            "retention_analysis:\n<Subject 1>: fully_preserved - retained.\n\n"
            "overall_soundscape:\nQuiet hum.\n\n"
            "non_diegetic_music:\nN/A"
        )
        with self.assertRaises(PromptFormatError) as ctx:
            prompt_sections(missing_body, "Ref2VA")
        self.assertEqual(ctx.exception.missing_fields, ["detailed_description"])
        self.assertIn("detailed_description", str(ctx.exception))

    def test_extract_official_sections_supports_structured_lists_and_top_level_keys(self):
        structured = {
            "workflow_id": "default",
            "prompt_sections": {
                "subject_definitions": ["<Subject 1> is the cat.", "<Subject 2> is the room."],
                "summary": "summary: [reference generation] A cat naps.",
                "retention_analysis": "<Subject 1>: fully_preserved - cat retained.",
                "detailed_description": "[Shot 1] <Subject 1> naps peacefully in <Subject 2>.",
                "overall_soundscape": "Soft purring.",
                "non_diegetic_music": None,
            },
        }
        sections, missing, empty = extract_official_sections(structured, "Ref2VA")
        self.assertEqual(missing, [])
        self.assertEqual(empty, [])
        self.assertEqual(tuple(sections.keys()), REF_FIELDS)
        self.assertEqual(sections["subject_definitions"], "<Subject 1> is the cat.\n<Subject 2> is the room.")
        self.assertEqual(sections["summary"], "[reference generation] A cat naps.")
        self.assertEqual(sections["non_diegetic_music"], "N/A")

        # Empty detailed_description must be reported in empty_fields (not silently accepted)
        empty_case = {
            "prompt_sections": {**structured["prompt_sections"], "detailed_description": "   "}
        }
        _, missing2, empty2 = extract_official_sections(empty_case, "Ref2VA")
        self.assertEqual(missing2, [])
        self.assertEqual(empty2, ["detailed_description"])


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
            "config_json": {**(seeded.get("config_json") or {}), "guide_id": "minimax-h3"},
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
            "workflows": [{"id": "default", "name": "default", "path": str(settings.workflow_template_path), "api_json": {}, "input_bindings": [], "enabled": True}],
        }
        task_dir = root / "task"
        task_dir.mkdir(parents=True, exist_ok=True)
        return settings, admin, model, normalized, task_dir

    async def test_context_ir_accepts_structured_prompt_sections_and_builds_canonical_prompt(self):
        with tempfile.TemporaryDirectory() as raw:
            settings, admin, model, normalized, task_dir = self._setup_env(Path(raw))
            try:
                captured_messages = []

                async def fake_complete(self_client, provider, messages, *, max_tokens=None, response_format=None):
                    captured_messages.append(messages)
                    self_client.last_response_metadata = {"model": provider["model"], "finish_reason": "stop"}
                    return json.dumps({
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
                    })

                with patch("media_gateway.context_ir.OpenAICompatibleClient.complete", new=fake_complete):
                    updated, ir = await run_context_ir(
                        settings=settings, admin=admin, model=model, normalized=normalized, task_dir=task_dir
                    )

                self.assertEqual(len(captured_messages), 1)
                user_msg = captured_messages[0][1]["content"]
                for field in REF_FIELDS:
                    self.assertIn(field, user_msg)
                self.assertEqual(tuple(ir["prompt_sections"].keys()), REF_FIELDS)
                self.assertIn("detailed_description:\nCinematic anime style.", updated["prompt"])
                self.assertFalse(ir.get("format_repaired"))
            finally:
                admin.close()

    async def test_context_ir_auto_repairs_missing_detailed_description_once(self):
        with tempfile.TemporaryDirectory() as raw:
            settings, admin, model, normalized, task_dir = self._setup_env(Path(raw))
            try:
                calls = []

                async def fake_complete(self_client, provider, messages, *, max_tokens=None, response_format=None):
                    calls.append(messages)
                    self_client.last_response_metadata = {"model": provider["model"], "finish_reason": "stop"}
                    if len(calls) == 1:
                        # Simulate qwen4-35b-a3b omitting detailed_description on attempt 1
                        return json.dumps({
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
                        })
                    # Repair pass only supplies the missing section
                    return json.dumps({
                        "prompt_sections": {
                            "detailed_description": "Soft dimly lit anime style.\n[Shot 1] <Subject 1> rests her hand gently on the companion's cheek inside the car."
                        }
                    })

                with patch("media_gateway.context_ir.OpenAICompatibleClient.complete", new=fake_complete):
                    updated, ir = await run_context_ir(
                        settings=settings, admin=admin, model=model, normalized=normalized, task_dir=task_dir
                    )

                self.assertEqual(len(calls), 2)
                # Second call explicitly asked to fill detailed_description
                self.assertIn("detailed_description", calls[1][-1]["content"])
                self.assertTrue(ir.get("format_repaired"))
                self.assertEqual(tuple(ir["prompt_sections"].keys()), REF_FIELDS)
                self.assertIn("rests her hand gently", updated["prompt"])
                trace = json.loads((task_dir / "ir_trace.json").read_text(encoding="utf-8"))
                self.assertEqual(trace["format_repair"]["status"], "completed")
                self.assertEqual(trace["format_repair"]["repaired_fields"], ["detailed_description"])
            finally:
                admin.close()

    async def test_context_ir_reports_exact_missing_field_when_repair_still_incomplete(self):
        with tempfile.TemporaryDirectory() as raw:
            settings, admin, model, normalized, task_dir = self._setup_env(Path(raw))
            try:
                calls = []

                async def fake_complete(self_client, provider, messages, *, max_tokens=None, response_format=None):
                    calls.append(messages)
                    self_client.last_response_metadata = {"model": provider["model"], "finish_reason": "stop"}
                    return json.dumps({
                        "workflow_id": "default",
                        "prompt_sections": {
                            "subject_definitions": "<Subject 1> is the woman.",
                            "summary": "[reference generation] A scene.",
                            "retention_analysis": "<Subject 1>: fully_preserved - retained.",
                            "overall_soundscape": "Quiet room.",
                            "non_diegetic_music": "N/A",
                        },
                    })

                with patch("media_gateway.context_ir.OpenAICompatibleClient.complete", new=fake_complete):
                    with self.assertRaises(LLMError) as ctx:
                        await run_context_ir(
                            settings=settings, admin=admin, model=model, normalized=normalized, task_dir=task_dir
                        )

                self.assertEqual(len(calls), 2)
                self.assertEqual(ctx.exception.code, "IR_PROMPT_FORMAT")
                self.assertIn("detailed_description", str(ctx.exception))
                trace = json.loads((task_dir / "ir_trace.json").read_text(encoding="utf-8"))
                self.assertEqual(trace["format_repair"]["status"], "failed")
                self.assertEqual(trace["format_repair"]["remaining_missing"], ["detailed_description"])
            finally:
                admin.close()


if __name__ == "__main__":
    unittest.main()

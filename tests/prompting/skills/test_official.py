from __future__ import annotations

import unittest

from comfyui2api.prompting.skills.official import (
    REF_FIELDS,
    PromptFormatError,
    extract_official_sections,
    format_official_prompt,
    h3_mode,
    manifest,
    prompt_sections,
    read_official,
)


class OfficialH3SkillTests(unittest.TestCase):
    def test_should_match_recorded_hashes_when_loading_official_files(self):
        info = manifest()
        self.assertEqual(info["repository"], "MiniMax-AI/MiniMax-H3")
        self.assertTrue(info["commit"])
        self.assertIn(
            "integrated_multimodal_description", read_official("references/base-en.txt")
        )
        self.assertIn("subject_definitions", read_official("references/ref-en.txt"))

    def test_should_select_h3_mode_when_interpreting_request_media(self):
        self.assertEqual(h3_mode({"mode": "text", "images": []}), "T2VA")
        self.assertEqual(h3_mode({"mode": "image", "images": [{}]}), "I2VA")
        self.assertEqual(
            h3_mode({"mode": "image", "images": [{}], "keyframe_role": "last"}), "L2VA"
        )
        self.assertEqual(h3_mode({"mode": "image", "images": [{}, {}]}), "FL2VA")
        self.assertEqual(h3_mode({"mode": "reference", "images": [{}]}), "Ref2VA")

    def test_should_validate_field_order_when_formatting_prompt(self):
        prompt = (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            "integrated_multimodal_description: [Shot 1] A small action.\n\n"
            "overall_soundscape: Quiet room tone.\n\n"
            "non_diegetic_music: N/A"
        )
        sections = prompt_sections(prompt, "I2VA")
        self.assertEqual(
            sections["integrated_multimodal_description"], "[Shot 1] A small action."
        )
        self.assertEqual(
            sections["keyframe_alignment"]
            .splitlines()[0]
            .startswith("For the target video"),
            True,
        )
        self.assertEqual(format_official_prompt(sections, "I2VA"), prompt)

    def test_should_parse_sections_when_input_has_duplicates_markdown_and_whitespace(
        self,
    ):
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

    def test_should_report_diagnostics_when_required_fields_are_missing_or_empty(self):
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

    def test_should_extract_sections_when_input_uses_lists_or_top_level_keys(self):
        structured = {
            "workflow_id": "default",
            "prompt_sections": {
                "subject_definitions": [
                    "<Subject 1> is the cat.",
                    "<Subject 2> is the room.",
                ],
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
        self.assertEqual(
            sections["subject_definitions"],
            "<Subject 1> is the cat.\n<Subject 2> is the room.",
        )
        self.assertEqual(sections["summary"], "[reference generation] A cat naps.")
        self.assertEqual(sections["non_diegetic_music"], "N/A")

        # Empty detailed_description must be reported in empty_fields (not silently accepted)
        empty_case = {
            "prompt_sections": {
                **structured["prompt_sections"],
                "detailed_description": "   ",
            }
        }
        _, missing2, empty2 = extract_official_sections(empty_case, "Ref2VA")
        self.assertEqual(missing2, [])
        self.assertEqual(empty2, ["detailed_description"])

import unittest

from media_gateway.official_skills import SKILL_ID, h3_mode, manifest, prompt_sections, read_official, skill_bundle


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

    def test_skill_bundle_includes_mode_specific_official_reference(self):
        text, trace = skill_bundle([{
            "id": SKILL_ID, "name": "Official", "content": read_official("SKILL.md"), "enabled": True
        }], {"mode": "reference", "images": [{}], "seconds": 1})
        self.assertIn("references/ref-en.txt", text)
        self.assertEqual(trace[0]["mode"], "Ref2VA")


if __name__ == "__main__":
    unittest.main()

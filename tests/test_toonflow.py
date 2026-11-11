from __future__ import annotations

import unittest
from pathlib import Path


class ToonflowFileTests(unittest.TestCase):
    def test_is_self_contained_and_has_required_literals(self) -> None:
        path = Path(__file__).resolve().parents[1] / "toonflow" / "mediaGateway.ts"
        text = path.read_text(encoding="utf-8")
        self.assertIn("export default {", text)
        self.assertIn('id: "mediaGateway"', text)
        self.assertIn('label: "ComfyUI2API"', text)
        self.assertIn('models: [', text)
        self.assertNotIn("models: MODEL_IDS.map", text)
        self.assertNotIn("imageRatios: RATIOS", text)
        self.assertNotIn("resolution: RESOLUTIONS", text)
        self.assertIn('version: "3.4.0"', text)
        self.assertIn("async generateVideo", text)
        self.assertIn("async generateImage", text)
        self.assertNotIn('field: "apiKey"', text)
        self.assertIn('field: "gatewayToken"', text)
        self.assertNotIn("/events?cancel_on_disconnect=true", text)
        self.assertIn("/v1/tasks/", text)
        self.assertIn("/v1/videos/generations", text)
        self.assertIn("Idempotency-Key", text)
        self.assertIn("/cancel", text)
        self.assertIn("minimaxh3-context-ir", text)
        self.assertIn("minimaxh3-local-context-ir", text)
        self.assertIn("MEDIA_TASK_CANCELLED", text)
        self.assertIn("tool.fetch", text)
        self.assertIn("context.signal", text)
        self.assertIn("The gateway task is already accepted", text)
        self.assertIn("const keyframeRequest", text)
        self.assertIn("if (!keyframeRequest &&", text)
        self.assertIn('"first_frame"', text)
        self.assertNotIn("import ", text)
        self.assertNotIn("require(", text)
        self.assertNotIn("process.", text)


if __name__ == "__main__":
    unittest.main()





from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from comfyui2api.workflows.builder import EXPECTED_TEMPLATE_SHA256, _sha256, build_graph
from comfyui2api.workflows.normalization import VideoRequest, normalize_video_request
from tests.support.settings import TEMPLATE, make_settings


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_should_preserve_keyframes_when_building_custom_h3_graph(self) -> None:
        graph_text = TEMPLATE.read_text(encoding="utf-8")
        graph, metadata = build_graph(
            TEMPLATE,
            api_json=graph_text,
            input_bindings=[],
            request={
                "prompt": "custom api graph",
                "seconds": 15,
                "mode": "image",
                "keyframe_role": "first",
                "resolution": "360P",
                "ratio": "16:9",
                "seed": 23,
                "acceleration": "h3-larry6",
                "ref_image_size": "match",
                "output_node_id": "7",
            },
            uploaded_media={
                "images": [{"filename": "first.png"}, {"filename": "last.png"}],
                "videos": [],
                "audios": [],
            },
            task_id="custom_api",
        )
        self.assertEqual(metadata["workflow_source"], "api_json")
        self.assertEqual(graph["3"]["inputs"]["mode"], "image")
        self.assertEqual(graph["40"]["inputs"]["fl2va_model"], ["13", 0])
        self.assertNotIn("ref2va_model", graph["40"]["inputs"])

    def test_should_preserve_frozen_workflow_when_selecting_profiles(self) -> None:
        self.assertEqual(_sha256(TEMPLATE), EXPECTED_TEMPLATE_SHA256)
        request = {
            "prompt": "reference test",
            "seconds": 5,
            "mode": "reference",
            "resolution": "480P",
            "ratio": "16:9",
            "seed": 17,
            "acceleration": "h3-larry6",
            "ref_image_size": "match",
        }
        media = {"images": [{"filename": "input/ref.png"}], "videos": [], "audios": []}
        graph, metadata = build_graph(
            TEMPLATE, request=request, uploaded_media=media, task_id="vid_test"
        )
        self.assertEqual(graph["58"]["inputs"]["steps"], 6)
        self.assertIn("45", graph)
        self.assertEqual(json.loads(graph["2"]["inputs"]["media_state"]), media)
        self.assertEqual(metadata["width"], 864)
        self.assertEqual(metadata["height"], 480)

        native_graph, _ = build_graph(
            TEMPLATE,
            request={**request, "acceleration": "h3-native25"},
            uploaded_media=media,
            task_id="vid_test_25",
        )
        self.assertNotIn("45", native_graph)
        self.assertEqual(native_graph["48"]["class_type"], "KSamplerSelect")
        self.assertEqual(native_graph["58"]["inputs"]["steps"], 25)

    def test_should_bind_both_frames_when_duration_is_integral(self) -> None:
        frame_request = {
            "prompt": "first and last frame test",
            "seconds": 15,
            "mode": "image",
            "keyframe_role": "first",
            "resolution": "360P",
            "ratio": "16:9",
            "seed": 19,
            "acceleration": "h3-larry6",
            "ref_image_size": "match",
        }
        media = {
            "images": [{"filename": "input/first.png"}, {"filename": "input/last.png"}],
            "videos": [],
            "audios": [],
        }
        graph, metadata = build_graph(
            TEMPLATE, request=frame_request, uploaded_media=media, task_id="vid_frames"
        )
        self.assertEqual(graph["3"]["inputs"]["mode"], "image")
        self.assertEqual(graph["13"]["class_type"], "UNETLoader")
        self.assertEqual(
            graph["13"]["inputs"]["unet_name"],
            "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        )
        self.assertEqual(graph["40"]["inputs"]["fl2va_model"], ["13", 0])
        self.assertNotIn("ref2va_model", graph["40"]["inputs"])
        self.assertEqual(metadata["seconds"], 15)
        with self.assertRaisesRegex(ValueError, "整数秒"):
            normalize_video_request(
                VideoRequest(
                    model="minimax-h3-easy-unified-v1",
                    prompt="bad duration",
                    duration=1.5,
                    mode="text",
                ),
                make_settings(Path(tempfile.gettempdir())),
            )


from comfyui2api.workflows.builder import order_custom_combo_inputs


def test_should_load_combo_options_when_restoring_custom_selection():
    inputs = {"choice": "Turbo", "index": 1, "option1": "Native", "option2": "Turbo"}
    graph = {"4:41": {"class_type": "CustomCombo", "inputs": dict(inputs)}}
    order_custom_combo_inputs(graph)
    assert graph["4:41"]["inputs"] == inputs
    assert list(graph["4:41"]["inputs"]) == ["option1", "option2", "index", "choice"]

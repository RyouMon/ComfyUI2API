from __future__ import annotations

import json

import pytest

from comfyui2api.workflows.images import build_image_graph


@pytest.mark.parametrize(
    ("node_type", "first"),
    [("MiniMaxH3ImageConditioning", 0), ("TextEncodeQwenImage21", 1)],
)
def test_should_fill_image_sockets_when_references_have_explicit_order(
    node_type, first
):
    request = {
        "seed": 10,
        "prompt": "Two vases",
        "output_node_id": "1",
        "workflow_api_json": {
            "1": {
                "class_type": node_type,
                "inputs": {"prompt": "", "images.image_1": None},
            }
        },
        "workflow_input_bindings": [
            {"key": "prompt", "node_id": "1", "field": "prompt"},
            {"key": "images", "node_id": "1", "field": "images.image_1"},
        ],
    }
    graph, _ = build_image_graph(
        request, {"images": [{"name": "teal.png"}, {"name": "red.png"}]}, "test"
    )
    assert graph["1"]["inputs"] == {
        "prompt": "Two vases",
        f"images.image_{first}": ["gateway_image_1", 0],
        f"images.image_{first + 1}": ["gateway_image_2", 0],
    }
    assert [graph[f"gateway_image_{i}"]["inputs"]["image"] for i in (1, 2)] == [
        "teal.png",
        "red.png",
    ]


import copy
from uuid import UUID

from comfyui2api.workflows.ui import api_graph_to_ui_workflow
from tests.support.settings import TEMPLATE
from tests.support.ui_workflow import _assert_workflow, _fixture, _sample_object_info


@pytest.mark.parametrize("name", ["offline", "sockets", "dynamic_combo", "layout"])
def test_should_match_fixed_output_when_converting_without_mutating_input(name):
    case = _fixture(f"{name}.json")
    expected = case.pop("expected")
    original = copy.deepcopy(case)
    first = api_graph_to_ui_workflow(**case)
    _assert_workflow(first, expected)
    assert case == original
    # Per-conversion state must not leak into a later conversion of the same graph.
    first["nodes"][0]["outputs"].clear()
    _assert_workflow(api_graph_to_ui_workflow(**case), expected)


def test_should_match_complete_canvas_when_loading_frozen_h3_template():
    graph = json.loads(TEMPLATE.read_text(encoding="utf-8-sig"))
    result = api_graph_to_ui_workflow(
        graph, workflow_id="cffd5c9c-6df4-48fd-82e3-d73fa8af1563"
    )
    _assert_workflow(result, _fixture("h3.expected.json"))


def test_should_assign_default_ids_when_graph_is_empty():
    first = api_graph_to_ui_workflow({})
    second = api_graph_to_ui_workflow({"bad": {}}, workflow_id="")
    assert UUID(first["id"]).version == UUID(second["id"]).version == 4
    assert first.pop("id") != second.pop("id")
    assert first == second
    assert first["last_node_id"] == first["last_link_id"] == 0
    assert first["nodes"] == first["links"] == []


@pytest.mark.parametrize(("first", "second"), [(2, 3), (3, 2)])
def test_should_follow_input_order_when_graph_contains_cycle(first, second):
    graph = {
        "1": {
            "class_type": "Join",
            "inputs": {"left": [first, 0], "right": [second, 0]},
        },
        "2": {"class_type": "Loop", "inputs": {"other": ["3", 0]}},
        "3": {"class_type": "Loop", "inputs": {"other": ["2", 0]}},
    }
    wf = api_graph_to_ui_workflow(graph, workflow_id="loop")
    assert [(node["id"], node["pos"]) for node in wf["nodes"]] == [
        (second, [440, 0]),
        (first, [880, 0]),
        (1, [1320, 0]),
    ]
    assert wf["links"] == [
        [1, first, 0, second, 0, "*"],
        [2, second, 0, first, 0, "*"],
        [3, first, 0, 1, 0, "*"],
        [4, second, 0, 1, 1, "*"],
    ]


def test_should_detach_widget_defaults_when_copying_graph():
    graph = {1: {"class_type": "Node", "inputs": {"extra": {"values": [1]}}}}
    info = {
        "Node": {
            "input": {"required": {"text": ["STRING", {"default": {"values": [2]}}]}}
        }
    }
    (node,) = api_graph_to_ui_workflow(graph, info)["nodes"]
    node["widgets_values_named"]["text"]["values"].append(3)
    node["widgets_values_named"]["extra"]["values"].append(4)
    assert graph[1]["inputs"]["extra"]["values"] == [1]
    assert info["Node"]["input"]["required"]["text"][1]["default"]["values"] == [2]


def test_should_preserve_subgraphs_and_widgets_when_converting_dynamic_combos():
    graph = {
        "4:41": {
            "class_type": "CustomCombo",
            "inputs": {
                "option1": "Native 20-step",
                "option2": "Turbo Larry v4 - 4-step",
                "index": 1,
                "choice": "Turbo Larry v4 - 4-step",
            },
        },
        "6:60": {
            "class_type": "RandomNoise",
            "inputs": {"noise_seed": 123456789},
        },
        "6:58": {
            "class_type": "BasicScheduler",
            "inputs": {
                "model": ["4:41", 0],
                "scheduler": "simple",
                "steps": ["4:41", 1],
                "denoise": 1.0,
            },
        },
        "7": {
            "class_type": "SaveVideo",
            "inputs": {
                "video": ["6:58", 0],
                "filename_prefix": "media-gateway/tsk_demo",
                "format": "mp4",
                "format.codec": "h264",
                "format.codec.encoding": "auto",
                "codec": "auto",
            },
        },
    }

    wf = api_graph_to_ui_workflow(graph, _sample_object_info())
    assert wf["version"] == 0.4
    assert wf["last_node_id"] >= 7
    assert wf["last_link_id"] == 3
    assert len(wf["nodes"]) == 4
    assert len(wf["links"]) == 3

    by_type = {node["type"]: node for node in wf["nodes"]}
    assert all(isinstance(node["id"], int) and node["id"] > 0 for node in wf["nodes"])
    assert by_type["SaveVideo"]["id"] == 7

    # RandomNoise appends control_after_generate ("fixed") after noise_seed
    assert by_type["RandomNoise"]["widgets_values"] == [123456789, "fixed"]
    assert by_type["RandomNoise"]["widgets_values_named"]["noise_seed"] == 123456789

    # CustomCombo places choice, index, option1, option2 in LiteGraph order
    assert by_type["CustomCombo"]["widgets_values"] == [
        "Turbo Larry v4 - 4-step",
        1,
        "Native 20-step",
        "Turbo Larry v4 - 4-step",
    ]

    # BasicScheduler keeps linked widget slot placeholder & marks widget metadata
    sched = by_type["BasicScheduler"]
    steps_input = next(item for item in sched["inputs"] if item["name"] == "steps")
    assert steps_input["widget"] == {"name": "steps"}
    assert isinstance(steps_input["link"], int)
    assert sched["widgets_values"] == ["simple", 20, 1.0]

    # SaveVideo expands COMFY_DYNAMICCOMBO_V3 nested fields
    assert by_type["SaveVideo"]["widgets_values"] == [
        "media-gateway/tsk_demo",
        "mp4",
        "h264",
        "auto",
        "auto",
    ]

    # Every link references valid node IDs and output/input slots
    node_by_id = {n["id"]: n for n in wf["nodes"]}
    for link_id, src_id, src_slot, dst_id, dst_slot, link_type in wf["links"]:
        assert src_id in node_by_id
        assert dst_id in node_by_id
        assert link_id in node_by_id[src_id]["outputs"][src_slot]["links"]
        assert node_by_id[dst_id]["inputs"][dst_slot]["link"] == link_id
        assert isinstance(link_type, str) and link_type

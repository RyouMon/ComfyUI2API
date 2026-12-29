from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest

from media_gateway.comfy import ComfyUIClient
from media_gateway.ui_workflow import api_graph_to_ui_workflow
from media_gateway.workflow import build_graph

TEMPLATE = Path(__file__).resolve().parents[1] / "workflow" / "API模板.json"
FIXTURES = Path(__file__).parent / "fixtures" / "ui_workflow"


def _fixture(filename: str) -> dict:
    return json.loads((FIXTURES / filename).read_text(encoding="utf-8"))


def _assert_workflow(actual: dict, expected: dict) -> None:
    # Preserve serialization order and distinguish False, 0 and 0.0.
    assert json.dumps(actual, ensure_ascii=False, indent=2) == json.dumps(
        expected, ensure_ascii=False, indent=2,
    )


@pytest.mark.parametrize("name", ["offline", "sockets", "dynamic_combo", "layout"])
def test_conversion_matches_fixed_workflow_without_mutating_inputs(name):
    case = _fixture(f"{name}.json")
    expected = case.pop("expected")
    original = copy.deepcopy(case)
    first = api_graph_to_ui_workflow(**case)
    _assert_workflow(first, expected)
    assert case == original
    # Per-conversion state must not leak into a later conversion of the same graph.
    first["nodes"][0]["outputs"].clear()
    _assert_workflow(api_graph_to_ui_workflow(**case), expected)


def test_frozen_h3_template_matches_complete_offline_workflow():
    graph = json.loads(TEMPLATE.read_text(encoding="utf-8-sig"))
    result = api_graph_to_ui_workflow(graph, workflow_id="cffd5c9c-6df4-48fd-82e3-d73fa8af1563")
    _assert_workflow(result, _fixture("h3.expected.json"))


def test_default_ids_and_empty_graph():
    first = api_graph_to_ui_workflow({})
    second = api_graph_to_ui_workflow({"bad": {}}, workflow_id="")
    assert UUID(first["id"]).version == UUID(second["id"]).version == 4
    assert first.pop("id") != second.pop("id")
    assert first == second
    assert first["last_node_id"] == first["last_link_id"] == 0
    assert first["nodes"] == first["links"] == []


@pytest.mark.parametrize(("first", "second"), [(2, 3), (3, 2)])
def test_cycle_layout_follows_input_order_instead_of_hash_order(first, second):
    graph = {
        "1": {"class_type": "Join", "inputs": {"left": [first, 0], "right": [second, 0]}},
        "2": {"class_type": "Loop", "inputs": {"other": ["3", 0]}},
        "3": {"class_type": "Loop", "inputs": {"other": ["2", 0]}},
    }
    wf = api_graph_to_ui_workflow(graph, workflow_id="loop")
    assert [(node["id"], node["pos"]) for node in wf["nodes"]] == [
        (second, [440, 0]), (first, [880, 0]), (1, [1320, 0]),
    ]
    assert wf["links"] == [
        [1, first, 0, second, 0, "*"], [2, second, 0, first, 0, "*"],
        [3, first, 0, 1, 0, "*"], [4, second, 0, 1, 1, "*"],
    ]


def test_widget_and_default_objects_are_detached_from_the_source_graph():
    graph = {1: {"class_type": "Node", "inputs": {"extra": {"values": [1]}}}}
    info = {"Node": {"input": {"required": {"text": ["STRING", {"default": {"values": [2]}}]}}}}
    node, = api_graph_to_ui_workflow(graph, info)["nodes"]
    node["widgets_values_named"]["text"]["values"].append(3)
    node["widgets_values_named"]["extra"]["values"].append(4)
    assert graph[1]["inputs"]["extra"]["values"] == [1]
    assert info["Node"]["input"]["required"]["text"][1]["default"]["values"] == [2]


def _settings():
    return SimpleNamespace(
        comfyui_base_url="http://mock-comfy",
        comfyui_bearer_token="",
        comfyui_timeout_seconds=5.0,
        task_timeout_seconds=2.0,
        poll_seconds=0.001,
    )


@pytest.mark.parametrize("supplied", [None, {}, {"id": "original", "nodes": []}])
def test_submit_embeds_the_full_workflow_or_forwards_the_supplied_one(supplied):
    case = _fixture("sockets.json")
    sent = []
    lookups = []

    async def handler(request: httpx.Request):
        if request.url.path == "/prompt":
            sent.append(json.loads(request.content))
            return httpx.Response(200, json={"prompt_id": "fixed-prompt"})
        name = request.url.path.removeprefix("/object_info/")
        lookups.append(name)
        if name not in case["object_info"]:
            return httpx.Response(404)
        return httpx.Response(200, json={name: case["object_info"][name]})

    async def run():
        client = ComfyUIClient(_settings(), transport=httpx.MockTransport(handler))
        await client.start()
        try:
            return await client.submit(case["graph"], "fixed-prompt", ui_workflow=supplied)
        finally:
            await client.close()

    assert asyncio.run(run()) == "fixed-prompt"
    payload, = sent
    assert payload["prompt"] == case["graph"]
    assert payload["prompt_id"] == "fixed-prompt"
    workflow = payload["extra_data"]["extra_pnginfo"]["workflow"]
    if supplied is not None:
        assert not lookups
        assert workflow == supplied
    else:
        assert sorted(lookups) == ["ExternalSource", "FrameMix", "ImageSource"]
        assert UUID(workflow["id"]).version == 4
        _assert_workflow(workflow, {**case["expected"], "id": workflow["id"]})


def _sample_object_info() -> dict:
    return {
        "RandomNoise": {
            "input": {"required": {"noise_seed": ["INT", {"default": 0, "control_after_generate": True}]}},
            "input_order": {"required": ["noise_seed"]},
            "output": ["NOISE"],
            "output_name": ["NOISE"],
        },
        "CustomCombo": {
            "input": {"required": {"choice": ["COMBO", {"options": ["A", "B"]}]}},
            "input_order": {"required": ["choice"]},
            "output": ["STRING", "INT"],
            "output_name": ["STRING", "INDEX"],
        },
        "BasicScheduler": {
            "input": {
                "required": {
                    "model": ["MODEL"],
                    "scheduler": [["simple", "normal"], {"default": "simple"}],
                    "steps": ["INT", {"default": 20}],
                    "denoise": ["FLOAT", {"default": 1.0}],
                }
            },
            "input_order": {"required": ["model", "scheduler", "steps", "denoise"]},
            "output": ["SIGMAS"],
            "output_name": ["SIGMAS"],
        },
        "SaveVideo": {
            "input": {
                "required": {
                    "video": ["VIDEO"],
                    "filename_prefix": ["STRING", {"default": "video/ComfyUI"}],
                    "format": [
                        "COMFY_DYNAMICCOMBO_V3",
                        {
                            "options": [
                                {
                                    "key": "mp4",
                                    "inputs": {
                                        "required": {
                                            "codec": [
                                                "COMFY_DYNAMICCOMBO_V3",
                                                {
                                                    "options": [
                                                        {
                                                            "key": "h264",
                                                            "inputs": {
                                                                "optional": {
                                                                    "encoding": [
                                                                        "COMFY_DYNAMICCOMBO_V3",
                                                                        {"options": [{"key": "auto", "inputs": {}}]},
                                                                    ]
                                                                }
                                                            },
                                                        }
                                                    ]
                                                },
                                            ]
                                        }
                                    },
                                }
                            ]
                        },
                    ],
                },
                "optional": {
                    "codec": ["COMFY_DYNAMICCOMBO_V3", {"options": [{"key": "auto", "inputs": {}}]}],
                },
            },
            "input_order": {"required": ["video", "filename_prefix", "format"], "optional": ["codec"]},
            "output": ["VIDEO"],
            "output_name": ["video"],
        },
    }


def test_api_graph_to_ui_workflow_handles_subgraph_ids_widgets_and_dynamic_combos():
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
    assert by_type["SaveVideo"]["widgets_values"] == ["media-gateway/tsk_demo", "mp4", "h264", "auto", "auto"]

    # Every link references valid node IDs and output/input slots
    node_by_id = {n["id"]: n for n in wf["nodes"]}
    for link_id, src_id, src_slot, dst_id, dst_slot, link_type in wf["links"]:
        assert src_id in node_by_id
        assert dst_id in node_by_id
        assert link_id in node_by_id[src_id]["outputs"][src_slot]["links"]
        assert node_by_id[dst_id]["inputs"][dst_slot]["link"] == link_id
        assert isinstance(link_type, str) and link_type


def test_submit_always_sends_extra_pnginfo_workflow_and_caches_object_info():
    async def run():
        object_info = _sample_object_info()
        object_info_calls: list[str] = []
        submitted_payloads: list[dict] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/object_info/"):
                ct = request.url.path.removeprefix("/object_info/")
                object_info_calls.append(ct)
                if ct in object_info:
                    return httpx.Response(200, json={ct: object_info[ct]}, request=request)
                return httpx.Response(404, request=request)
            if request.url.path == "/prompt":
                body = json.loads(request.content)
                submitted_payloads.append(body)
                return httpx.Response(200, json={"prompt_id": body["prompt_id"]}, request=request)
            return httpx.Response(404, request=request)

        graph = {
            "60": {"class_type": "RandomNoise", "inputs": {"noise_seed": 42}},
            "7": {
                "class_type": "SaveVideo",
                "inputs": {
                    "video": ["60", 0],
                    "filename_prefix": "media-gateway/test",
                    "format": "mp4",
                    "format.codec": "h264",
                    "format.codec.encoding": "auto",
                    "codec": "auto",
                },
            },
        }
        client = ComfyUIClient(_settings(), transport=httpx.MockTransport(handler))
        await client.start()
        try:
            await client.submit(graph, "p1")
            await client.submit(graph, "p2")
        finally:
            await client.close()

        assert len(submitted_payloads) == 2
        # object_info fetched once per class_type and reused from cache on second submit
        assert sorted(object_info_calls) == ["RandomNoise", "SaveVideo"]

        for payload in submitted_payloads:
            wf = payload["extra_data"]["extra_pnginfo"]["workflow"]
            assert wf["version"] == 0.4
            assert wf["last_link_id"] == 1
            assert len(wf["nodes"]) == 2
            save_node = next(n for n in wf["nodes"] if n["type"] == "SaveVideo")
            assert save_node["widgets_values"] == ["media-gateway/test", "mp4", "h264", "auto", "auto"]

    asyncio.run(run())


def test_submit_still_attaches_workflow_when_object_info_returns_404():
    async def run():
        submitted_payloads: list[dict] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/prompt":
                body = json.loads(request.content)
                submitted_payloads.append(body)
                return httpx.Response(200, json={"prompt_id": body["prompt_id"]}, request=request)
            return httpx.Response(404, request=request)

        graph, _ = build_graph(
            TEMPLATE,
            request={"prompt": "sunrise over ocean", "seconds": 1, "seed": 777, "mode": "image"},
            uploaded_media={"images": [], "videos": [], "audios": []},
            task_id="tsk_offline_wf",
        )
        client = ComfyUIClient(_settings(), transport=httpx.MockTransport(handler))
        await client.start()
        try:
            await client.submit(graph, "p-offline")
        finally:
            await client.close()

        assert len(submitted_payloads) == 1
        wf = submitted_payloads[0]["extra_data"]["extra_pnginfo"]["workflow"]
        assert wf["version"] == 0.4
        assert len(wf["nodes"]) == len(graph)
        assert wf["last_link_id"] == len(wf["links"])
        prompt_node = next(n for n in wf["nodes"] if n["id"] == 8)
        assert prompt_node["widgets_values_named"]["value"] == "sunrise over ocean"

    asyncio.run(run())

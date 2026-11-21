"""Regressions for opening downloaded ComfyUI media in the native canvas."""

import io
import json

import pytest
from PIL import Image, PngImagePlugin

from media_gateway.comfy import ComfyUIError
from media_gateway.image_output import prepare_image_output
from media_gateway.images import build_image_graph
from media_gateway.workflow import order_custom_combo_inputs


def png_with_metadata(**fields):
    tags = PngImagePlugin.PngInfo()
    for key, value in fields.items():
        tags.add_text(key, json.dumps(value, ensure_ascii=False))
    buf = io.BytesIO()
    Image.new("RGBA", (32, 32), "teal").save(buf, format="PNG", pnginfo=tags)
    return buf.getvalue()


@pytest.mark.parametrize("fmt", ["webp", "jpeg"])
def test_conversion_round_trips_prompt_and_separate_canvas_workflow(fmt):
    fields = {
        "prompt": {"1": {"class_type": "Example", "inputs": {"text": "青瓷🏺"}}},
        "workflow": {"version": 0.4, "nodes": [{"id": 1, "pos": [153, 72]}], "links": []},
    }
    source = png_with_metadata(**fields)
    converted = prepare_image_output(source, fmt, (32, 32))
    assert prepare_image_output(converted, fmt, (32, 32)) == converted
    with Image.open(io.BytesIO(converted)) as image:
        assert image.format == fmt.upper()
        exif = image.getexif()
        for key, tag in (("prompt", 0x0110), ("workflow", 0x010F)):
            name, value = exif[tag].split(":", 1)
            assert name == key and json.loads(value) == fields[key]
    back = prepare_image_output(converted, "png", (32, 32))
    with Image.open(io.BytesIO(back)) as image:
        assert {k: json.loads(image.text[k]) for k in fields} == fields


def test_dimension_validation_also_runs_on_passthrough():
    with pytest.raises(ComfyUIError) as exc:
        prepare_image_output(png_with_metadata(), "png", (64, 32))
    assert exc.value.code == "OUTPUT_DIMENSION_MISMATCH"


def test_image_with_no_upstream_metadata_stays_unattributed():
    with Image.open(io.BytesIO(prepare_image_output(png_with_metadata(), "webp", (32, 32)))) as image:
        assert not image.getexif()


def test_oversize_workflow_does_not_break_jpeg_download():
    source = png_with_metadata(prompt={"text": "a" * 70000})
    with Image.open(io.BytesIO(prepare_image_output(source, "jpeg", (32, 32)))) as image:
        image.load()
        assert image.format == "JPEG" and 0x0110 not in image.getexif()


@pytest.mark.parametrize(("node_type", "first"), [("MiniMaxH3ImageConditioning", 0), ("TextEncodeQwenImage21", 1)])
def test_reference_images_fill_canvas_sockets_in_order(node_type, first):
    request = {
        "seed": 10, "prompt": "Two vases", "output_node_id": "1",
        "workflow_api_json": {"1": {"class_type": node_type, "inputs": {"prompt": "", "images.image_1": None}}},
        "workflow_input_bindings": [
            {"key": "prompt", "node_id": "1", "field": "prompt"},
            {"key": "images", "node_id": "1", "field": "images.image_1"},
        ],
    }
    graph, _ = build_image_graph(request, {"images": [{"name": "teal.png"}, {"name": "red.png"}]}, "test")
    assert graph["1"]["inputs"] == {
        "prompt": "Two vases", f"images.image_{first}": ["gateway_image_1", 0],
        f"images.image_{first + 1}": ["gateway_image_2", 0],
    }
    assert [graph[f"gateway_image_{i}"]["inputs"]["image"] for i in (1, 2)] == ["teal.png", "red.png"]


def test_custom_combo_options_are_loaded_before_its_selection():
    inputs = {"choice": "Turbo", "index": 1, "option1": "Native", "option2": "Turbo"}
    graph = {"4:41": {"class_type": "CustomCombo", "inputs": dict(inputs)}}
    order_custom_combo_inputs(graph)
    assert graph["4:41"]["inputs"] == inputs
    assert list(graph["4:41"]["inputs"]) == ["option1", "option2", "index", "choice"]

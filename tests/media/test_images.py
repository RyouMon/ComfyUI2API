from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from comfyui2api.clients.comfyui import ComfyUIError
from comfyui2api.media.images import prepare_image_output
from tests.support.image_output import png_with_metadata


@pytest.mark.parametrize("fmt", ["webp", "jpeg"])
def test_should_retain_prompt_and_canvas_when_converting_image(fmt):
    fields = {
        "prompt": {"1": {"class_type": "Example", "inputs": {"text": "青瓷🏺"}}},
        "workflow": {
            "version": 0.4,
            "nodes": [{"id": 1, "pos": [153, 72]}],
            "links": [],
        },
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


def test_should_validate_dimensions_when_passing_through_original():
    with pytest.raises(ComfyUIError) as exc:
        prepare_image_output(png_with_metadata(), "png", (64, 32))
    assert exc.value.code == "OUTPUT_DIMENSION_MISMATCH"


def test_should_omit_unavailable_metadata_when_upstream_sends_none():
    with Image.open(
        io.BytesIO(prepare_image_output(png_with_metadata(), "webp", (32, 32)))
    ) as image:
        assert not image.getexif()


def test_should_preserve_download_when_embedded_workflow_is_oversized():
    source = png_with_metadata(prompt={"text": "a" * 70000})
    with Image.open(
        io.BytesIO(prepare_image_output(source, "jpeg", (32, 32)))
    ) as image:
        image.load()
        assert image.format == "JPEG" and 0x0110 not in image.getexif()

import pytest

from comfyui2api.core.video_dimensions import stream_dimensions


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"tags": {"rotate": "90"}}, (576, 768)),
        ({"side_data_list": [{"rotation": -90}]}, (576, 768)),
        ({"tags": {"rotate": 180}, "side_data_list": [{"rotation": 90}]}, (768, 576)),
        ({"sample_aspect_ratio": "0:0"}, (720, 576)),
        ({"width": 0}, None),
        ({"height": None}, None),
    ],
)
def test_should_compute_display_size_when_probe_reports_non_square_pixels(metadata, expected):
    stream = {"width": 720, "height": 576, "sample_aspect_ratio": "16:15", **metadata}
    assert stream_dimensions(stream) == expected

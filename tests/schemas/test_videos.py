from __future__ import annotations

import pytest
from pydantic import ValidationError

from comfyui2api.preview import examples as ex
from comfyui2api.schemas.videos import VideoGenerationRequest


@pytest.mark.parametrize(
    "content",
    [
        [],
        [ex.text("   ")],
        [ex.text("a"), ex.text("b")],
        [ex.picture("first", "first_frame")],
        [ex.text("a"), ex.picture("a", "first_frame"), ex.picture("b", "first_frame")],
        [ex.text("a"), ex.picture("a", "last_frame"), ex.picture("b")],
        [
            ex.text("a"),
            {
                "type": "image_url",
                "image_url": {"url": "file:///C:/image.png"},
                "role": "reference_image",
            },
        ],
        [
            ex.text("a"),
            {
                "type": "image_url",
                "image_url": {"url": "data:audio/wav;base64,YQ=="},
                "role": "reference_image",
            },
        ],
    ],
)
def test_should_reject_content_when_media_roles_or_text_are_invalid(content):
    with pytest.raises(ValidationError):
        VideoGenerationRequest.model_validate(
            {"model": "minimaxh3", "content": content}
        )


def test_should_preserve_last_frame_when_first_frame_is_absent():
    req = VideoGenerationRequest.model_validate(
        ex.VIDEO_EXAMPLES["last_frame"]["value"]
    )
    assert req.inferred_mode() == "last_frame"
    with pytest.raises(ValidationError):
        VideoGenerationRequest.model_validate(
            {**ex.VIDEO_EXAMPLES["last_frame"]["value"], "mode": "first_frame"}
        )


def test_should_allow_extended_inputs_when_model_limits_differ_from_h3():
    # The generic protocol does not claim every model has H3's <=15s or n<=4 limits.
    req = VideoGenerationRequest.model_validate(
        {"model": "future-model", "content": [ex.text("a")], "duration": 30}
    )
    assert req.duration == 30
    audio_only = VideoGenerationRequest.model_validate(
        {
            "model": "magi-2",
            "content": [
                ex.text("a"),
                {
                    "type": "audio_url",
                    "audio_url": {"url": "https://example.com/a.wav"},
                    "role": "reference_audio",
                },
            ],
        }
    )
    assert audio_only.inferred_mode() == "reference"
    assert ex.H3_CAPS["duration"] == {"min": 1, "max": 15, "step": 1, "default": 1}
    assert "360P" in ex.H3_CAPS["resolutions"]

from __future__ import annotations

import pytest
from pydantic import ValidationError

from comfyui2api.preview import examples as ex
from comfyui2api.schemas.images import ImageGenerationRequest
from comfyui2api.schemas.videos import VideoGenerationRequest


@pytest.mark.parametrize(
    "model,base,key,value",
    [
        (ImageGenerationRequest, ex.IMAGE_EXAMPLES["text"]["value"], "stream", False),
        (
            ImageGenerationRequest,
            ex.IMAGE_EXAMPLES["text"]["value"],
            "watermark",
            False,
        ),
        (VideoGenerationRequest, ex.VIDEO_EXAMPLES["text"]["value"], "seconds", 1),
        (
            VideoGenerationRequest,
            ex.VIDEO_EXAMPLES["text"]["value"],
            "generateAudio",
            True,
        ),
        (
            VideoGenerationRequest,
            ex.VIDEO_EXAMPLES["text"]["value"],
            "generate_audio",
            True,
        ),
        (VideoGenerationRequest, ex.VIDEO_EXAMPLES["text"]["value"], "other", {}),
        (VideoGenerationRequest, ex.VIDEO_EXAMPLES["text"]["value"], "duration", 1.5),
        (VideoGenerationRequest, ex.VIDEO_EXAMPLES["text"]["value"], "duration", True),
        (ImageGenerationRequest, ex.IMAGE_EXAMPLES["text"]["value"], "n", 0),
        (ImageGenerationRequest, ex.IMAGE_EXAMPLES["text"]["value"], "seed", -1),
        (
            ImageGenerationRequest,
            ex.IMAGE_EXAMPLES["text"]["value"],
            "seed",
            9007199254740992,
        ),
    ],
)
def test_should_reject_invalid_fields_when_validating_generation_options(
    model, base, key, value
):
    with pytest.raises(ValidationError):
        model.model_validate({**base, key: value})

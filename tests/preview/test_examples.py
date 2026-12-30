from __future__ import annotations

import pytest

from comfyui2api.preview import examples as ex
from comfyui2api.schemas.images import ImageGenerationRequest
from comfyui2api.schemas.videos import VideoGenerationRequest


@pytest.mark.parametrize(
    "example", ex.VIDEO_EXAMPLES.values(), ids=list(ex.VIDEO_EXAMPLES)
)
def test_should_accept_video_examples_when_validating_documented_requests(example):
    request = VideoGenerationRequest.model_validate(example["value"])
    assert request.content


@pytest.mark.parametrize(
    "example", ex.IMAGE_EXAMPLES.values(), ids=list(ex.IMAGE_EXAMPLES)
)
def test_should_accept_image_examples_when_validating_documented_requests(example):
    ImageGenerationRequest.model_validate(example["value"])

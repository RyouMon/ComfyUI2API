from __future__ import annotations

import pytest
from pydantic import ValidationError

from comfyui2api.schemas.images import ImageGenerationRequest


@pytest.mark.parametrize(
    "extra",
    [
        {"width": 1024},
        {"width": 1024, "height": 1024},
        {"resolution": "custom"},
        {"width": 1024, "height": 1024, "resolution": "custom", "ratio": "1:1"},
    ],
)
def test_should_reject_dimensions_when_resolution_is_ambiguous(extra):
    with pytest.raises(ValidationError):
        ImageGenerationRequest.model_validate(
            {"model": "example-image", "prompt": "a", **extra}
        )


def test_should_reject_mask_when_source_is_missing():
    with pytest.raises(ValidationError):
        ImageGenerationRequest.model_validate(
            {
                "model": "example-image",
                "prompt": "a",
                "mask": {"url": "https://example.com/mask.png"},
            }
        )

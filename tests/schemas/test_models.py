from __future__ import annotations

from comfyui2api.preview import examples as ex
from comfyui2api.schemas.models import ModelList
from comfyui2api.schemas.tasks import TaskDetails


def test_should_validate_details_and_catalog_when_reading_documented_examples():
    TaskDetails.model_validate(ex.TASK_DETAILS)
    ModelList.model_validate({"data": [ex.VIDEO_MODEL, ex.IMAGE_MODEL]})

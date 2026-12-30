from __future__ import annotations

import pytest

from comfyui2api.preview import examples as ex
from comfyui2api.schemas.tasks import Task


@pytest.mark.parametrize(
    "task",
    [
        ex.QUEUED_TASK,
        ex.IMAGE_QUEUED,
        ex.COMPLETED_TASK,
        ex.IMAGE_COMPLETED,
        ex.CANCELLING_TASK,
        ex.CANCELLED_TASK,
        ex.PARTIAL_FAILURE,
    ],
)
def test_should_accept_task_examples_when_validating_lifecycle_states(task):
    Task.model_validate(task)

import pytest

from comfyui2api.generation.task_views import reported_progress


@pytest.mark.parametrize(
    "status,value,shown",
    [
        ("queued", 0, None),
        ("running", 0, None),
        ("running", 31, 31),
        ("failed", 0, 0),
        ("completed", 100, 100),
    ],
)
def test_should_report_measured_progress_when_task_state_changes(status, value, shown):
    assert reported_progress({"status": status, "progress": value}) == shown

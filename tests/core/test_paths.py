import pytest

from comfyui2api.core.exceptions import MediaInputError
from comfyui2api.core.paths import task_input_path


def test_should_reject_sibling_files_when_resolving_relative_task_inputs(tmp_path):
    task = tmp_path / "job"
    task.mkdir()
    (task / "ok").write_bytes(b"local")
    (tmp_path / "private").write_bytes(b"other")
    assert task_input_path(task, {"path": "ok"}) == task / "ok"
    with pytest.raises(MediaInputError):
        task_input_path(task, {"path": "../private"})

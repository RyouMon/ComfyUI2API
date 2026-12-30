from types import SimpleNamespace

from comfyui2api.mcp.tools.previews import _output_file_path
from tests.support.settings import make_settings


def test_should_hide_files_when_artifact_path_escapes_task_folder(tmp_path):
    settings = make_settings(tmp_path)
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=settings))
    )
    folder = settings.task_dir("job")
    folder.mkdir(exist_ok=True, parents=True)
    (folder.parent / "private").write_bytes(b"no")
    row = {"id": "job", "output": {"assets": [{"id": "image", "path": "../private"}]}}
    assert _output_file_path(request, row, "image") is None

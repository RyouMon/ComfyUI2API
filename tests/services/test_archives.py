import zipfile

from comfyui2api.services.archives import _legacy_video


def test_should_strip_external_paths_when_exporting_legacy_video(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    outside = tmp_path / "private.mp4"
    outside.write_bytes(b"private")
    task = {"video_path": str(outside)}
    files = []
    with zipfile.ZipFile(tmp_path / "export.zip", "w") as archive:
        _legacy_video(task, data, archive, "logs", files)
        assert archive.namelist() == []
    assert files == [] and task["video_path"] is None

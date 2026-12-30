from __future__ import annotations

import io
import json
import shutil
import subprocess
import zipfile
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from comfyui2api.main import create_app
from tests.support.settings import make_settings


@pytest.fixture
def gateway(tmp_path):
    settings = replace(make_settings(tmp_path), auth_password="log-preview-test")
    app = create_app(
        settings, httpx.MockTransport(lambda _: httpx.Response(200, json={}))
    )
    with TestClient(app) as client:
        assert client.post(
            "/auth/login", json={"password": settings.auth_password}
        ).is_success
        yield client, app.state


def add_log(state, kind, status, assets=None, **fields):
    log_id = state.admin.create_request_log(
        model_id="model", mode="direct", input_data={}, normalized={}
    )
    task_id = "tsk_" + log_id[4:]
    store = state.manager.store
    store.create(
        task_id,
        {"media_type": kind, "prompt": "p", "model": "model", "request_log_id": log_id},
    )
    store.update(
        task_id,
        status=status,
        output_json=json.dumps({"assets": assets}) if assets else None,
        **fields,
    )
    state.admin.update_request_log(log_id, task_id=task_id, status=status)
    return task_id


def test_should_serve_original_and_preview_when_outputs_are_partial(gateway):
    client, state = gateway
    assets = [
        {
            "id": f"output-{n}",
            "type": "image",
            "path": f"outputs/{n}.png",
            "mime_type": "image/png",
            "filename": f"{n}.png",
        }
        for n in (1, 2)
    ]
    task_id = add_log(state, "image", "failed", assets)
    path = state.settings.task_dir(task_id) / assets[0]["path"]
    path.parent.mkdir()
    image = Image.new("RGB", (360, 120), "red")
    image.paste("blue", (120, 0, 240, 120))
    image.save(path)

    (log,) = client.get("/admin/requests").json()["data"]
    output_url = f"/v1/tasks/{task_id}/outputs/output-1"
    assert log["preview"] == {
        "type": "image",
        "count": 2,
        "url": output_url + "?thumbnail=true",
    }
    response = client.get(log["preview"]["url"])
    assert response.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(response.content)) as tile:
        assert tile.size == (160, 160)
        assert (
            tile.getpixel((0, 80))[2] > 245
        )  # Cropped to the center; no red sidebars.
    assert client.get(output_url).content == path.read_bytes()
    download = client.get(output_url, params={"thumbnail": "true", "download": "true"})
    assert (
        download.content == path.read_bytes()
        and "attachment" in download.headers["content-disposition"]
    )
    client.cookies.clear()
    assert client.get(log["preview"]["url"]).status_code == 401


def test_should_hide_preview_when_outputs_are_inaccessible(gateway):
    client, state = gateway
    for status in ("queued", "failed", "cancelled"):
        add_log(state, "video", status)
    state.admin.create_request_log(
        model_id="model", mode="direct", input_data={}, normalized={}
    )
    deleted = add_log(
        state, "video", "completed", video_path="videos/legacy.mp4", deleted=1
    )
    logs = client.get("/admin/requests").json()["data"]
    assert len(logs) == 5 and all(log["preview"] is None for log in logs)
    assert (
        client.get(f"/v1/tasks/{deleted}/outputs/output-1?thumbnail=true").status_code
        == 404
    )


def test_should_retain_task_and_outputs_when_deleting_request_log(gateway):
    client, state = gateway
    log_id = state.admin.create_request_log(
        model_id="model", mode="direct", input_data={}, normalized={}
    )
    task_id = "tsk_" + log_id[4:]
    asset = {
        "id": "output-1",
        "type": "image",
        "path": "outputs/result.png",
        "mime_type": "image/png",
        "filename": "result.png",
    }
    state.manager.store.create(
        task_id,
        {
            "media_type": "image",
            "prompt": "p",
            "model": "model",
            "request_log_id": log_id,
        },
    )
    state.manager.store.update(
        task_id, status="completed", output_json=json.dumps({"assets": [asset]})
    )
    state.admin.update_request_log(log_id, task_id=task_id, status="completed")
    output_path = state.settings.task_dir(task_id) / asset["path"]
    output_path.parent.mkdir(parents=True)
    output_path.write_bytes(b"original-output")

    response = client.request("DELETE", "/admin/requests", json={"ids": [log_id]})
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert state.admin.get_request_log(log_id) is None
    assert state.manager.store.get(task_id) is not None
    assert output_path.read_bytes() == b"original-output"
    assert (
        client.get(f"/v1/tasks/{task_id}/outputs/output-1").content
        == b"original-output"
    )
    assert client.get("/admin/requests").json()["data"] == []


def test_should_omit_absolute_paths_when_exporting_task_archive(gateway):
    client, state = gateway
    log_id = state.admin.create_request_log(
        model_id="model", mode="direct", input_data={}, normalized={}
    )
    task_id = "tsk_" + log_id[4:]
    state.manager.store.create(
        task_id,
        {
            "media_type": "image",
            "prompt": "p",
            "model": "model",
            "request_log_id": log_id,
        },
    )
    state.manager.store.update(
        task_id, status="failed", error_code="TEST", error_message="failure"
    )
    state.admin.update_request_log(
        log_id, task_id=task_id, status="failed", error_message="failure"
    )
    task_folder = state.settings.task_dir(task_id)
    (task_folder / "workflow.json").write_text("{}", encoding="utf-8")

    response = client.post("/admin/requests/export", json={"ids": [log_id]})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert "manifest.json" in names
        assert any(name.endswith("/request-log.json") for name in names)
        assert any(name.endswith("/task.json") for name in names)
        assert any(name.endswith("/files/task/workflow.json") for name in names)
        assert all(
            not name.startswith(("/", "\\")) and ":" not in name.split("/", 1)[0]
            for name in names
        )


@pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="requires FFmpeg to create and decode a video"
)
def test_should_extract_first_frame_when_previewing_legacy_video(gateway):
    client, state = gateway
    relative_path = "videos/legacy.mp4"
    source = state.settings.data_dir / relative_path
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=256x144",
            "-frames:v",
            "2",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
    )
    task_id = add_log(state, "video", "completed", video_path=relative_path)
    (log,) = client.get("/admin/requests").json()["data"]
    assert log["preview"] == {
        "type": "video",
        "count": 1,
        "url": f"/v1/tasks/{task_id}/outputs/output-1?thumbnail=true",
    }
    response = client.get(log["preview"]["url"])
    assert response.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(response.content)) as tile:
        assert tile.size == (160, 160) and tile.getpixel((80, 80))[0] > 240

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from comfyui2api.main import create_app
from comfyui2api.workflows.presets import open_h3_regenerate_2k_preset
from tests.support.settings import make_settings


def fake_mp4_data_url(
    payload: bytes = b"\x00\x00\x00\x18ftypmp42fake-video-bytes",
) -> str:
    return "data:video/mp4;base64," + base64.b64encode(payload).decode("ascii")


class UpscaleComfyBackend:
    def __init__(self) -> None:
        self.uploads: list[dict[str, str]] = []
        self.jobs: dict[str, dict] = {}
        self.submit_calls = 0
        self.fail_on_submit_call: int | None = None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(
                200, json={"system": {}, "devices": []}, request=request
            )
        if path == "/upload/image":
            content = request.content.decode("latin-1", errors="ignore")
            filename = "video.mp4"
            if 'filename="' in content:
                filename = content.split('filename="', 1)[1].split('"', 1)[0]
            subfolder = "comfyui2api/test"
            if 'name="subfolder"' in content:
                part = content.split('name="subfolder"', 1)[1].split("\r\n\r\n", 1)[1]
                subfolder = part.split("\r\n", 1)[0].strip()
            self.uploads.append({"name": filename, "subfolder": subfolder})
            return httpx.Response(
                200,
                json={"name": filename, "subfolder": subfolder, "type": "input"},
                request=request,
            )
        if path == "/prompt":
            self.submit_calls += 1
            if self.fail_on_submit_call == self.submit_calls:
                raise httpx.ConnectError(
                    "ComfyUI temporary disconnect", request=request
                )
            data = json.loads(request.content)
            pid = data["prompt_id"]
            self.jobs[pid] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": pid}, request=request)
        if path == "/queue":
            return httpx.Response(
                200, json={"queue_running": [], "queue_pending": []}, request=request
            )
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            graph = self.jobs.get(pid)
            if not graph:
                return httpx.Response(200, json={}, request=request)
            output_node = "42" if "42" in graph else "7"
            return httpx.Response(
                200,
                json={
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {
                            output_node: {
                                "videos": [
                                    {
                                        "filename": f"{pid}.mp4",
                                        "subfolder": "",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                    }
                },
                request=request,
            )
        if path == "/view":
            return httpx.Response(
                200,
                content=b"\x00\x00\x00\x18ftypmp42upscaled-2k-bytes",
                headers={"content-type": "video/mp4"},
                request=request,
            )
        if path.startswith("/object_info/"):
            return httpx.Response(200, json={}, request=request)
        return httpx.Response(404, request=request)


def wait_task(client: TestClient, task_id: str) -> dict:
    last = None
    for _ in range(150):
        resp = client.get(f"/v1/tasks/{task_id}")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in ("completed", "failed", "cancelled"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"Task did not finish in time: {last}")


@pytest.fixture
def upscale_env(tmp_path: Path):
    backend = UpscaleComfyBackend()
    app = create_app(make_settings(tmp_path), httpx.MockTransport(backend))
    with TestClient(app) as client:
        admin = app.state.admin
        instances = admin.list_comfyui_instances()
        instance_id = instances[0]["id"]
        preset = open_h3_regenerate_2k_preset()["model"]
        preset["comfyui_instance_id"] = instance_id
        preset["ir_use_all"] = True
        admin.upsert("video_models", preset)
        yield client, backend, app

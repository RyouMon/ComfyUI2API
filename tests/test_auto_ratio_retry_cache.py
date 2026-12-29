from __future__ import annotations

import base64
import io
import json
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from PIL import Image, PngImagePlugin
from fastapi.testclient import TestClient

from media_gateway.main import create_app
from test_gateway import make_settings


def png_data_url(width: int, height: int, color: str = "royalblue") -> str:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def exif_rotated_jpeg_data_url(raw_width: int, raw_height: int, orientation: int = 6) -> str:
    buf = io.BytesIO()
    img = Image.new("RGB", (raw_width, raw_height), "seagreen")
    exif = Image.Exif()
    exif[274] = orientation
    img.save(buf, format="JPEG", exif=exif)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


class DynamicComfyBackend:
    def __init__(self) -> None:
        self.offline = False
        self.fail_on_submit_call: int | None = None
        self.fail_on_upload_call: int | None = None
        self.fail_job_once = False
        self.submit_calls = 0
        self.upload_calls = 0
        self.jobs: dict[str, dict] = {}
        self.completed_jobs: dict[str, dict] = {}
        self.in_queue: set[str] = set()
        self.requested_urls: list[str] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requested_urls.append(str(request.url))
        if self.offline:
            raise httpx.ConnectError("ComfyUI offline", request=request)
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {}, "devices": []}, request=request)
        if path == "/upload/image":
            self.upload_calls += 1
            if self.fail_on_upload_call == self.upload_calls:
                raise httpx.ConnectError("ComfyUI disconnected during upload", request=request)
            return httpx.Response(
                200,
                json={"name": f"ref-{self.upload_calls}.png", "subfolder": "test", "type": "input"},
                request=request,
            )
        if path == "/prompt":
            self.submit_calls += 1
            if self.fail_on_submit_call == self.submit_calls:
                raise httpx.ConnectError("ComfyUI disconnected during submit", request=request)
            data = json.loads(request.content)
            pid = data["prompt_id"]
            self.jobs[pid] = data["prompt"]
            self.completed_jobs[pid] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": pid}, request=request)
        if path == "/queue":
            return httpx.Response(
                200,
                json={"queue_running": [[1, pid, {}] for pid in self.in_queue], "queue_pending": []},
                request=request,
            )
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            if pid not in self.completed_jobs:
                return httpx.Response(200, json={}, request=request)
            if self.fail_job_once:
                self.fail_job_once = False
                return httpx.Response(
                    200,
                    json={pid: {"status": {"completed": True, "status_str": "error", "messages": ["OOM"]}}},
                    request=request,
                )
            graph = self.completed_jobs[pid]
            if "7" in graph and graph["7"].get("class_type") == "SaveVideo":
                return httpx.Response(
                    200,
                    json={
                        pid: {
                            "status": {"completed": True, "status_str": "success"},
                            "outputs": {"7": {"videos": [{"filename": f"{pid}.mp4", "subfolder": "", "type": "output"}]}},
                        }
                    },
                    request=request,
                )
            return httpx.Response(
                200,
                json={
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {"2": {"images": [{"filename": f"{pid}.png", "subfolder": "", "type": "output"}]}},
                    }
                },
                request=request,
            )
        if path == "/view":
            filename = request.url.params["filename"]
            pid = Path(filename).stem
            if filename.endswith(".mp4"):
                return httpx.Response(200, content=b"fake-mp4-video", headers={"content-type": "video/mp4"}, request=request)
            graph = self.completed_jobs[pid]
            width = int(graph["1"]["inputs"]["width"])
            height = int(graph["1"]["inputs"]["height"])
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("prompt", json.dumps(graph))
            out = io.BytesIO()
            Image.new("RGB", (width, height), "teal").save(out, format="PNG", pnginfo=metadata)
            return httpx.Response(200, content=out.getvalue(), headers={"content-type": "image/png"}, request=request)
        if path.startswith("/object_info/"):
            return httpx.Response(200, json={}, request=request)
        return httpx.Response(404, request=request)


class FakeLLMRouter:
    def __init__(self) -> None:
        self.vision_calls: list[dict] = []
        self.ir_calls: list[dict] = []
        self.vision_description_seq: list[str] = []
        self.ir_ratio: str | None = None
        self.fail_vision_on: int | None = None

    async def complete(self, provider, messages, *, max_tokens=None, response_format=None):
        is_vision = any(
            isinstance(msg.get("content"), list)
            and any(isinstance(part, dict) and part.get("type") == "image_url" for part in msg["content"])
            for msg in messages
        )
        if is_vision:
            self.vision_calls.append({"provider": dict(provider), "messages": messages})
            if self.fail_vision_on == len(self.vision_calls):
                raise RuntimeError("vision temporary outage")
            desc = (
                self.vision_description_seq[len(self.vision_calls) - 1]
                if len(self.vision_calls) <= len(self.vision_description_seq)
                else f"视觉观察 #{len(self.vision_calls)}"
            )
            return json.dumps({"description": desc, "uncertainties": []}, ensure_ascii=False)
        self.ir_calls.append({"provider": dict(provider), "messages": messages})
        user_content = messages[-1]["content"]
        payload = {"prompt": f"rewritten prompt #{len(self.ir_calls)}", "workflow_id": "default", "references": [], "notes": "ok"}
        if self.ir_ratio:
            payload["aspect_ratio"] = self.ir_ratio
        if "mediaUnderstanding" in user_content:
            payload["prompt"] = (
                "Setting: studio.\nSubject: cat.\nAction: blinking.\nCamera: static.\n"
                "Lighting & Color: soft daylight.\nAudio: quiet room tone."
            )
        return json.dumps(payload, ensure_ascii=False)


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
def env(tmp_path: Path):
    backend = DynamicComfyBackend()
    llm = FakeLLMRouter()

    async def fake_complete(self, provider, messages, *, max_tokens=None, response_format=None):
        self.last_response_metadata = {"usage": {"total_tokens": 42}}
        return await llm.complete(provider, messages, max_tokens=max_tokens, response_format=response_format)

    with patch("media_gateway.llm.OpenAICompatibleClient.complete", new=fake_complete):
        app = create_app(make_settings(tmp_path), httpx.MockTransport(backend))
        with TestClient(app) as client:
            admin = app.state.admin
            admin.upsert(
                "comfyui_instances",
                {
                    "id": "inst-main",
                    "name": "主 ComfyUI",
                    "base_url": "http://mock-comfy-v1",
                    "enabled": True,
                },
            )
            admin.upsert(
                "llm_providers",
                {
                    "id": "prov-vision",
                    "name": "Vision Provider",
                    "kind": "local",
                    "base_url": "http://mock-llm/v1",
                    "model": "vision-v1",
                    "models": [
                        {"model": "vision-v1", "name": "Vision V1"},
                        {"model": "vision-v2", "name": "Vision V2"},
                    ],
                    "enabled": True,
                },
            )
            admin.upsert(
                "model_guides",
                {
                    "id": "test-image-guide",
                    "name": "Test Image Guide",
                    "system_prompt": "Optimize image prompt.",
                    "skills_json": [
                        {"id": "img-any", "name": "Image", "content": "Write clean prompt.", "modes": ["text", "reference"], "enabled": True}
                    ],
                    "enabled": True,
                },
            )
            image_graph = {
                "1": {"class_type": "MiniMaxH3ImageConditioning", "inputs": {"width": 1024, "height": 1024, "prompt": "", "seed": 0, "images.image_0": None}},
                "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "test"}},
            }
            admin.upsert(
                "video_models",
                {
                    "id": "img-edit-ir",
                    "name": "Image Edit IR",
                    "enabled": True,
                    "context_ir_enabled": True,
                    "ir_provider_id": "prov-vision",
                    "ir_provider_ids": ["prov-vision"],
                    "comfyui_instance_id": "inst-main",
                    "config_json": {
                        "media_type": "image",
                        "guide_id": "test-image-guide",
                        "generation": {
                            "modes": ["text", "reference"],
                            "ratios": ["1:1", "16:9", "9:16", "4:3", "3:4"],
                            "resolutions": ["1MP", "custom"],
                            "max_images": 4,
                            "max_outputs": 4,
                            "custom_dimensions": {"min": 512, "max": 4096, "step": 16},
                            "defaults": {"mode": "text", "ratio": "1:1", "resolution": "1MP", "output_format": "png"},
                        },
                    },
                    "workflows": [
                        {
                            "id": "default",
                            "name": "default",
                            "api_json": image_graph,
                            "comfyui_instance_id": "inst-main",
                            "output_node_id": "2",
                            "input_bindings": [
                                {"key": "seed", "node_id": "1", "field": "seed"},
                                {"key": "prompt", "node_id": "1", "field": "prompt"},
                                {"key": "width", "node_id": "1", "field": "width"},
                                {"key": "height", "node_id": "1", "field": "height"},
                                {"key": "images", "node_id": "1", "field": "images.image_0"},
                            ],
                            "enabled": True,
                        }
                    ],
                },
            )
            yield client, backend, llm, app


def test_models_expose_auto_ratio_for_both_image_and_video(env):
    client, _, _, _ = env
    models = client.get("/v1/models").json()["data"]
    image_models = [m for m in models if m["type"] == "image"]
    video_models = [m for m in models if m["type"] == "video"]
    assert image_models and video_models
    for item in image_models + video_models:
        assert item["capabilities"]["ratios"][0] == "auto"


def test_auto_ratio_matches_input_image_and_exif_orientation(env):
    client, backend, _, _ = env
    # 1. Portrait 600x900 (2:3) image edit at 1MP -> 832x1248
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "change dress color to red",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [{"url": png_data_url(600, 900), "name": "portrait.png"}],
        },
        headers={"Idempotency-Key": "auto-img-portrait"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    assert task["outputs"][0]["width"] == 832
    assert task["outputs"][0]["height"] == 1248
    detail = client.get(f"/v1/tasks/{task['id']}/details").json()
    assert detail["normalized_request"]["ratio"] == "2:3"
    assert detail["normalized_request"]["width"] == 832
    assert detail["normalized_request"]["height"] == 1248

    # 2. Non-standard 1200x1500 (4:5) image edit preserves 4:5 closely
    res2 = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "add sunglasses",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [{"url": png_data_url(1200, 1500), "name": "four-five.png"}],
        },
        headers={"Idempotency-Key": "auto-img-4-5"},
    )
    assert res2.status_code == 202, res2.text
    task2 = wait_task(client, res2.json()["id"])
    assert task2["status"] == "completed", task2
    w2, h2 = task2["outputs"][0]["width"], task2["outputs"][0]["height"]
    assert abs((w2 / h2) - 0.8) < 0.02

    # 3. EXIF orientation=6 swaps raw 900x600 into display 600x900 (portrait)
    res3 = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "brighten lighting",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [{"url": exif_rotated_jpeg_data_url(900, 600, orientation=6), "name": "phone.jpg"}],
        },
        headers={"Idempotency-Key": "auto-img-exif"},
    )
    assert res3.status_code == 202, res3.text
    task3 = wait_task(client, res3.json()["id"])
    assert task3["status"] == "completed", task3
    assert task3["outputs"][0]["width"] < task3["outputs"][0]["height"]
    assert (task3["outputs"][0]["width"], task3["outputs"][0]["height"]) == (832, 1248)


def test_auto_ratio_text_only_uses_context_ir_or_default(env):
    client, _, llm, _ = env
    llm.ir_ratio = "9:16"
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": True,
            "prompt": "vertical phone wallpaper of starry mountains",
            "ratio": "auto",
            "resolution": "1MP",
        },
        headers={"Idempotency-Key": "auto-t2i-ir"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    assert task["outputs"][0]["width"] < task["outputs"][0]["height"]
    detail = client.get(f"/v1/tasks/{task['id']}/details").json()
    assert detail["normalized_request"]["ratio"] == "9:16"

    # Direct text-only auto ratio falls back to model default concrete ratio (1:1)
    res2 = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "minimal logo",
            "ratio": "auto",
            "resolution": "1MP",
        },
        headers={"Idempotency-Key": "auto-t2i-direct"},
    )
    assert res2.status_code == 202, res2.text
    task2 = wait_task(client, res2.json()["id"])
    assert task2["status"] == "completed", task2
    assert task2["outputs"][0]["width"] == task2["outputs"][0]["height"] == 1024


def test_auto_ratio_video_follows_input_image_and_uses_valid_h3_combo(env):
    client, backend, _, _ = env
    # Portrait 720x1280 (9:16) first frame -> standard H3 9:16
    res = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimaxh3",
            "context_ir": False,
            "ratio": "auto",
            "resolution": "480P",
            "duration": 1,
            "content": [
                {"type": "text", "text": "gentle wind blows through hair"},
                {"type": "image_url", "image_url": {"url": png_data_url(720, 1280), "name": "first.png"}, "role": "first_frame"},
            ],
        },
        headers={"Idempotency-Key": "auto-vid-9-16"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    graph = list(backend.jobs.values())[-1]
    assert graph["3"]["inputs"]["aspect_ratio"] == "9:16"
    assert graph["3"]["inputs"]["resolution"] == "480P"
    assert graph["3"]["inputs"]["width"] < graph["3"]["inputs"]["height"]

    # Non-preset 1200x1500 (4:5) first frame -> H3 gets resolution="custom" + exact aligned 4:5 + valid combo aspect_ratio
    res2 = client.post(
        "/v1/videos/generations",
        json={
            "model": "minimaxh3",
            "context_ir": False,
            "ratio": "auto",
            "resolution": "480P",
            "duration": 1,
            "content": [
                {"type": "text", "text": "camera slowly pushes in"},
                {"type": "image_url", "image_url": {"url": png_data_url(1200, 1500), "name": "photo45.png"}, "role": "first_frame"},
            ],
        },
        headers={"Idempotency-Key": "auto-vid-4-5"},
    )
    assert res2.status_code == 202, res2.text
    task2 = wait_task(client, res2.json()["id"])
    assert task2["status"] == "completed", task2
    graph2 = list(backend.jobs.values())[-1]
    assert graph2["3"]["inputs"]["resolution"] == "custom"
    assert graph2["3"]["inputs"]["aspect_ratio"] in {"1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"}
    assert abs((graph2["3"]["inputs"]["width"] / graph2["3"]["inputs"]["height"]) - 0.8) < 0.04


def test_custom_api_json_h3_easy_without_node_8_normalizes_auto_ratio_and_reports_node_errors(env, tmp_path):
    from media_gateway.comfy import ComfyUIClient, ComfyUIError
    from media_gateway.workflow import ASPECT_RATIOS
    import asyncio
    import httpx

    client, backend, _, app = env
    # Subgraph-exported MiniMaxH3Easy workflow (like minimaxh3-dasiwa-context-ir) binds prompt directly on Node 3 without Node 8
    dasiwa_graph = {
        "2": {"class_type": "MiniMaxH3EasyMediaLoader", "inputs": {"media_state": "{}"}},
        "3": {
            "class_type": "MiniMaxH3Easy",
            "inputs": {
                "mode": "image",
                "prompt": "",
                "resolution": "720P",
                "aspect_ratio": "16:9",
                "width": 1280,
                "height": 720,
                "seconds": 5,
                "keyframe_role": "first",
                "ref_image_size": "match",
            },
        },
        "7": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "media-gateway/test"}},
    }
    bindings = [
        {"key": "media_state", "label": "media_state", "node_id": "2", "field": "media_state"},
        {"key": "mode", "label": "mode", "node_id": "3", "field": "mode"},
        {"key": "resolution", "label": "resolution", "node_id": "3", "field": "resolution"},
        {"key": "ratio", "label": "ratio", "node_id": "3", "field": "aspect_ratio"},
        {"key": "width", "label": "width", "node_id": "3", "field": "width"},
        {"key": "height", "label": "height", "node_id": "3", "field": "height"},
        {"key": "seconds", "label": "seconds", "node_id": "3", "field": "seconds"},
        {"key": "keyframe_role", "label": "keyframe_role", "node_id": "3", "field": "keyframe_role"},
        {"key": "ref_image_size", "label": "ref_image_size", "node_id": "3", "field": "ref_image_size"},
        {"key": "filename_prefix", "label": "filename_prefix", "node_id": "7", "field": "filename_prefix"},
        {"key": "prompt", "label": "prompt", "node_id": "3", "field": "prompt"},
    ]
    app.state.admin.upsert(
        "video_models",
        {
            "id": "dasiwa-custom-h3",
            "name": "Dasiwa Custom H3",
            "enabled": True,
            "context_ir_enabled": False,
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "api_json": dasiwa_graph,
                    "input_bindings": bindings,
                    "comfyui_url": "http://mock-comfy",
                    "output_node_id": "7",
                    "enabled": True,
                }
            ],
        },
    )

    # 832x1152 (13:18) reference photo with ratio="auto", resolution="720P"
    res = client.post(
        "/v1/videos/generations",
        json={
            "model": "dasiwa-custom-h3",
            "context_ir": False,
            "ratio": "auto",
            "resolution": "720P",
            "duration": 5,
            "content": [
                {"type": "text", "text": "2D anime scene"},
                {"type": "image_url", "image_url": {"url": png_data_url(832, 1152), "name": "13x18.png"}, "role": "first_frame"},
            ],
        },
        headers={"Idempotency-Key": "dasiwa-auto-13-18"},
    )
    assert res.status_code == 202, res.text
    task = wait_task(client, res.json()["id"])
    assert task["status"] == "completed", task
    submitted = list(backend.jobs.values())[-1]
    assert submitted["3"]["inputs"]["resolution"] == "custom"
    assert submitted["3"]["inputs"]["aspect_ratio"] in ASPECT_RATIOS
    assert submitted["3"]["inputs"]["width"] == 832
    assert submitted["3"]["inputs"]["height"] == 1152

    # Verify ComfyUI HTTP 400 node_errors details are surfaced in error message
    async def _reject_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation"},
                "node_errors": {
                    "3": {
                        "class_type": "MiniMaxH3Easy",
                        "errors": [{"message": "Value not in list", "details": "aspect_ratio: '13:18' not in ['1:1', '16:9']"}],
                    }
                },
            },
            request=request,
        )

    async def _check_error() -> None:
        c = ComfyUIClient(app.state.settings, transport=httpx.MockTransport(_reject_handler), base_url="http://mock-comfy")
        await c.start()
        try:
            with pytest.raises(ComfyUIError) as exc_info:
                await c.submit({"3": {"class_type": "MiniMaxH3Easy", "inputs": {}}}, "pid-test")
            assert "节点 3 (MiniMaxH3Easy)" in str(exc_info.value)
            assert "aspect_ratio: '13:18'" in str(exc_info.value)
        finally:
            await c.close()

    client.portal.call(_check_error)


def test_breakpoint_retry_skips_completed_understanding_and_ir_after_comfyui_reconnect(env):
    client, backend, llm, app = env
    backend.offline = True
    img = png_data_url(800, 600, "crimson")
    accepted = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": True,
            "prompt": "make it sunset",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [{"url": img, "name": "scene.png"}],
        },
        headers={"Idempotency-Key": "retry-after-comfy-down"},
    )
    assert accepted.status_code == 202, accepted.text
    tid = accepted.json()["id"]
    failed = wait_task(client, tid)
    assert failed["status"] == "failed", failed
    assert failed["error"]["code"] == "COMFYUI_UNAVAILABLE"
    assert failed["error"]["retryable"] is True
    assert len(llm.vision_calls) == 1
    assert len(llm.ir_calls) == 1

    # Also update the ComfyUI instance URL and bring ComfyUI back online before retrying.
    app.state.admin.upsert(
        "comfyui_instances",
        {"id": "inst-main", "name": "主 ComfyUI", "base_url": "http://mock-comfy-v2", "enabled": True},
        "inst-main",
    )
    backend.offline = False
    retried = client.post(f"/v1/tasks/{tid}/retry")
    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "queued"
    assert retried.json()["version"] > failed["version"]

    completed = wait_task(client, tid)
    assert completed["status"] == "completed", completed
    # Crucial: neither media understanding nor prompt rewriting ran a second time!
    assert len(llm.vision_calls) == 1
    assert len(llm.ir_calls) == 1
    assert any(url.startswith("http://mock-comfy-v2/") for url in backend.requested_urls)
    assert completed["outputs"][0]["width"] > completed["outputs"][0]["height"]

    # Completed task cannot be retried
    conflict = client.post(f"/v1/tasks/{tid}/retry")
    assert conflict.status_code == 409


def test_breakpoint_retry_handles_text_only_submission_unknown_and_partial_n(env):
    client, backend, llm, _ = env
    # Text-only task fails during /prompt while offline -> comfy_prompt_id was pre-saved,
    # ComfyUI never received it. Retry must verify history/queue and resubmit cleanly.
    backend.offline = True
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": True,
            "prompt": "minimal ceramic cup",
            "ratio": "1:1",
            "resolution": "1MP",
            "n": 2,
        },
        headers={"Idempotency-Key": "retry-text-partial"},
    )
    assert res.status_code == 202
    tid = res.json()["id"]
    failed = wait_task(client, tid)
    assert failed["status"] == "failed"
    assert len(llm.ir_calls) == 1

    # Reconnect, succeed on output 1, disconnect on output 2
    backend.offline = False
    backend.fail_on_submit_call = 2
    r1 = client.post(f"/v1/tasks/{tid}/retry")
    assert r1.status_code == 202
    partial = wait_task(client, tid)
    assert partial["status"] == "failed", partial
    assert len(partial["outputs"]) == 1
    assert len(llm.ir_calls) == 1

    # Reconnect and retry again -> preserves output 1 and generates only output 2
    backend.fail_on_submit_call = None
    r2 = client.post(f"/v1/tasks/{tid}/retry")
    assert r2.status_code == 202
    done = wait_task(client, tid)
    assert done["status"] == "completed", done
    assert len(done["outputs"]) == 2
    assert len(llm.ir_calls) == 1
    assert len(backend.jobs) == 2


def test_media_understanding_cache_reuse_invalidation_and_refresh_toggle(env):
    client, _, llm, _ = env
    llm.vision_description_seq = [
        "初始观察：穿蓝色外套的角色。",
        "刷新后的新观察：穿深蓝色牛仔外套的角色。",
        "第二张全新素材的观察：咖啡馆木桌。",
    ]
    same_img = png_data_url(512, 512, "navy")
    other_img = png_data_url(512, 512, "saddlebrown")

    # Task 1: first time seeing same_img -> cache miss, 1 vision call
    t1 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "edit 1",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": same_img, "name": "hero.png"}],
            },
            headers={"Idempotency-Key": "cache-1"},
        ).json()["id"],
    )
    assert t1["status"] == "completed", t1
    assert len(llm.vision_calls) == 1
    d1 = client.get(f"/v1/tasks/{t1['id']}/details").json()
    assert d1["context_ir"]["media_observations"][0]["cached"] is False
    assert d1["context_ir"]["media_observations"][0]["summary"] == "初始观察：穿蓝色外套的角色。"

    # Task 2: same image reused -> cache hit, STILL 1 vision call!
    t2 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "edit 2 with different prompt",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": same_img, "name": "hero-renamed.png"}],
            },
            headers={"Idempotency-Key": "cache-2"},
        ).json()["id"],
    )
    assert t2["status"] == "completed", t2
    assert len(llm.vision_calls) == 1
    d2 = client.get(f"/v1/tasks/{t2['id']}/details").json()
    assert d2["context_ir"]["media_observations"][0]["cached"] is True
    assert d2["context_ir"]["media_observations"][0]["summary"] == "初始观察：穿蓝色外套的角色。"

    # Task 3: refresh_media_understanding=True -> forces fresh vision call and updates cache!
    t3 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "edit 3 refresh",
                "ratio": "auto",
                "resolution": "1MP",
                "refresh_media_understanding": True,
                "images": [{"url": same_img, "name": "hero.png"}],
            },
            headers={"Idempotency-Key": "cache-3-refresh"},
        ).json()["id"],
    )
    assert t3["status"] == "completed", t3
    assert len(llm.vision_calls) == 2
    d3 = client.get(f"/v1/tasks/{t3['id']}/details").json()
    assert d3["context_ir"]["media_observations"][0]["cached"] is False
    assert d3["context_ir"]["media_observations"][0]["summary"] == "刷新后的新观察：穿深蓝色牛仔外套的角色。"

    # Task 4: same_img + brand new other_img without refresh -> same_img hits updated cache, other_img calls vision once!
    t4 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir",
                "prompt": "combine hero with table",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [
                    {"url": same_img, "name": "hero.png"},
                    {"url": other_img, "name": "table.png"},
                ],
            },
            headers={"Idempotency-Key": "cache-4-mixed"},
        ).json()["id"],
    )
    assert t4["status"] == "completed", t4
    assert len(llm.vision_calls) == 3
    d4 = client.get(f"/v1/tasks/{t4['id']}/details").json()
    assert d4["context_ir"]["media_observations"][0]["cached"] is True
    assert d4["context_ir"]["media_observations"][0]["summary"] == "刷新后的新观察：穿深蓝色牛仔外套的角色。"
    assert d4["context_ir"]["media_observations"][1]["cached"] is False
    assert d4["context_ir"]["media_observations"][1]["summary"] == "第二张全新素材的观察：咖啡馆木桌。"


def test_retry_after_mid_understanding_failure_reuses_cached_first_asset_and_supports_force_refresh(env):
    client, backend, llm, _ = env
    img1 = png_data_url(512, 512, "gold")
    img2 = png_data_url(512, 512, "orchid")
    llm.fail_vision_on = 2

    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "prompt": "merge both",
            "ratio": "auto",
            "resolution": "1MP",
            "images": [
                {"url": img1, "name": "one.png"},
                {"url": img2, "name": "two.png"},
            ],
        },
        headers={"Idempotency-Key": "mid-understanding-fail"},
    )
    assert res.status_code == 202
    tid = res.json()["id"]
    failed = wait_task(client, tid)
    assert failed["status"] == "failed"
    assert len(llm.vision_calls) == 2

    # Fix vision LLM and trigger default breakpoint retry: img1 hits cache, only img2 calls vision!
    llm.fail_vision_on = None
    backend.offline = True
    assert client.post(f"/v1/tasks/{tid}/retry").status_code == 202
    failed_comfy = wait_task(client, tid)
    assert failed_comfy["status"] == "failed"
    assert failed_comfy["error"]["code"] == "COMFYUI_UNAVAILABLE"
    assert len(llm.vision_calls) == 3  # Only img2 was analyzed (img1 hit cache)!
    assert len(llm.ir_calls) == 1

    # Now retry with explicit refresh_media_understanding=True -> re-understands BOTH images & rewrites prompt!
    backend.offline = False
    assert client.post(f"/v1/tasks/{tid}/retry", json={"refresh_media_understanding": True}).status_code == 202
    done = wait_task(client, tid)
    assert done["status"] == "completed", done
    assert len(llm.vision_calls) == 5  # Both img1 and img2 re-understood
    assert len(llm.ir_calls) == 2


def test_media_understanding_cache_is_isolated_by_vision_model(env):
    client, _, llm, _ = env
    img = png_data_url(512, 512, "coral")

    # Run with default vision-v1
    t1 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": "img-edit-ir:ir:prov-vision",
                "prompt": "edit v1",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": img, "name": "same.png"}],
            },
            headers={"Idempotency-Key": "cache-model-v1"},
        ).json()["id"],
    )
    assert t1["status"] == "completed", t1
    assert len(llm.vision_calls) == 1

    # Discover the vision-v2 model variant from /v1/models
    models = client.get("/v1/models?type=image").json()["data"]
    v2_model = next(m["id"] for m in models if m["base_model_id"] == "img-edit-ir" and m["context_ir"]["llm_model"] == "vision-v2")

    t2 = wait_task(
        client,
        client.post(
            "/v1/images/generations",
            json={
                "model": v2_model,
                "prompt": "edit v2",
                "ratio": "auto",
                "resolution": "1MP",
                "images": [{"url": img, "name": "same.png"}],
            },
            headers={"Idempotency-Key": "cache-model-v2"},
        ).json()["id"],
    )
    assert t2["status"] == "completed", t2
    assert len(llm.vision_calls) == 2


def test_breakpoint_retry_harvests_already_finished_comfyui_job_without_resubmitting(env):
    client, backend, _, app = env
    # Simulate ComfyUI accepting a job, then disconnecting during polling while ComfyUI finishes it.
    res = client.post(
        "/v1/images/generations",
        json={
            "model": "img-edit-ir",
            "context_ir": False,
            "prompt": "quiet lake",
            "ratio": "1:1",
            "resolution": "1MP",
        },
        headers={"Idempotency-Key": "harvest-finished-on-retry"},
    )
    assert res.status_code == 202
    tid = res.json()["id"]
    first = wait_task(client, tid)
    assert first["status"] == "completed"
    original_pid = next(iter(backend.completed_jobs))
    assert backend.submit_calls == 1

    # Simulate that the task had failed due to COMFYUI_UNAVAILABLE while ComfyUI already had original_pid in history.
    app.state.manager.store.update(
        tid,
        status="failed",
        stage="finished",
        error_code="COMFYUI_UNAVAILABLE",
        error_message="无法连接 ComfyUI",
        output_json=None,
        comfy_prompt_id=original_pid,
    )
    retried = client.post(f"/v1/tasks/{tid}/retry")
    assert retried.status_code == 202
    done = wait_task(client, tid)
    assert done["status"] == "completed", done
    assert backend.submit_calls == 1  # Harvested directly from /history/{pid}, no duplicate /prompt!



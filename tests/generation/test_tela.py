"""Exercise the public/admin APIs and durable worker without a GPU."""

import asyncio
import base64
import json
import os
import time
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from comfyui2api.clients.tela import job_error
from comfyui2api.main import create_app
from tests.support.assertions import wait
from tests.support.factories import PNG_BYTES, body, png_data_url
from tests.support.settings import make_settings
from tests.support.upscaling import fake_mp4_data_url

BACKENDS = "/admin/generation-backends"
MODELS = "/admin/generation-models"
SECRET = "tela-test-token"
BACKEND = {"id": "gpu", "name": "Tela GPU", "kind": "tela", "base_url": "http://tela", "token": SECRET}
PLAN = {"kind": "tela", "backend_id": "gpu", "upstream_model": "fl.safetensors"}
IMAGE = {
    "id": "still", "name": "Still", "plans": [{**PLAN, "upstream_model": "image.safetensors"}],
    "config_json": {"media_type": "image", "generation": {"custom_dimensions": {"min": 32, "max": 1024, "step": 32}}},
}
VIDEO = {
    "id": "motion", "name": "Motion", "config_json": {"media_type": "video", "generation": {"modes": ["text", "reference"]}},
    "plans": [{**PLAN, "mode_models": {"reference": "ref.safetensors"},
               "sampling_profiles": {"quick": {"steps": 4, "audio": "none"}}, "default_sampling_profile": "quick"}],
}
VIDEO_REQUEST = {"model": "motion", "content": [{"type": "text", "text": "a lake"}], "seed": 42, "duration": 1}
VIDEO_PATH = "/v1/videos/generations"
IMAGE_PATH = "/v1/images/generations"
KEY = {"Idempotency-Key": "once"}


class Server:
    def __init__(self):
        self.requests = []
        self.status = "completed"
        self.broken_download = False
        self.disconnect = False
        self.block_image = False
        self.upscalers = []
        self.weights = ["fl.safetensors", "ref.safetensors", "image.safetensors"]

    async def __call__(self, req):
        assert req.url.host == "tela"
        assert req.headers["Authorization"] == "Bearer " + SECRET
        self.requests.append(req)
        route = (req.method, req.url.path)
        if self.block_image and route == ("POST", "/v1/images/generations"):
            await asyncio.sleep(10)
        if self.disconnect and req.method == "POST":
            raise httpx.ReadError("lost response " + SECRET)
        if route == ("GET", "/v1/videos/remote/content"):
            return httpx.Response(200, content=b"bad" if self.broken_download else b"0000ftypisom")
        replies = {
            ("GET", "/health"): {"version": "test", "gpu": "CUDA"},
            ("GET", "/readyz"): {"ready": True},
            ("GET", "/v1/models"): {"data": [
                *({"id": weight, "capabilities": {"video": True}} for weight in self.weights),
                *({"id": weight, "upscaler": True, "capabilities": {"video": True}} for weight in self.upscalers),
            ]},
            ("POST", "/v1/images/generations"): {"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode()}]},
            ("POST", "/v1/videos"): {"id": "remote"},
            ("GET", "/v1/videos/remote"): {"id": "remote", "status": self.status, "progress": 47,
                                              "error": {"message": "GPU 0 out of memory " + SECRET}},
            ("DELETE", "/v1/videos/remote"): {"id": "remote", "deleted": True},
        }
        return httpx.Response(200, json=replies[route])

    def posted(self):
        return [req for req in self.requests if req.method == "POST"]


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    async def probe(path):
        return {"width": 608, "height": 352, "duration": 1.625}

    monkeypatch.setattr("comfyui2api.generation.tela.probe_video_info", probe)
    settings = replace(make_settings(tmp_path), seed_comfyui_models=False, poll_seconds=0.02)
    server = Server()
    app = create_app(settings, httpx.MockTransport(server))
    with TestClient(app) as client:
        assert client.get("/readyz").status_code == 503
        saved = client.post(BACKENDS, json=BACKEND)
        assert saved.status_code == 200 and SECRET not in saved.text
        for payload in (VIDEO, IMAGE):
            response = client.post(MODELS, json=payload)
            assert response.status_code == 200, response.text
        yield client, server, app


def submit(client, path=VIDEO_PATH, data=None):
    response = client.post(path, json=data or VIDEO_REQUEST, headers=KEY)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def test_should_publish_only_enabled_models_when_mixing_old_and_new_admin_routes(gateway):
    client, server, app = gateway
    assert client.get("/readyz").json()["backend"] == "tela"
    assert len(client.get(BACKENDS + "/gpu/health").json()["models"]) == 3
    bootstrap = client.get("/admin/bootstrap")
    assert SECRET not in bootstrap.text
    assert not bootstrap.json()["videoModels"] and len(bootstrap.json()["generationModels"]) == 2
    assert not client.get("/admin/comfyui-instances").json()["data"]
    assert client.patch("/admin/video-models/still", json={"enabled": False}).status_code == 404
    assert client.delete(BACKENDS + "/gpu").status_code == 409
    models = client.get("/v1/models")
    assert "safetensors" not in models.text and SECRET not in models.text
    assert {m["id"] for m in models.json()["data"]} == {"still", "motion"}
    assert client.patch(BACKENDS + "/gpu", json={"kind": "comfyui"}).status_code == 422
    assert client.patch(BACKENDS + "/gpu", json={"enabled": False}).status_code == 200
    assert not client.get("/v1/models").json()["data"]
    assert client.post(VIDEO_PATH, json=VIDEO_REQUEST, headers=KEY).status_code == 422
    assert not server.posted()
    client.patch(BACKENDS + "/gpu", json={"enabled": True})
    server.weights.clear()
    assert client.get("/readyz").status_code == 503


def test_should_keep_legacy_workflows_routable_when_adding_tela_to_an_existing_gateway(service):
    client, comfy, app = service
    legacy = client.get("/admin/video-models/test-image").json()
    instance_id = legacy["comfyui_instance_id"]
    assert client.post(BACKENDS, json={**BACKEND, "resource_group": "shared"}).is_success
    assert client.post(MODELS, json=IMAGE).is_success
    assert client.patch(BACKENDS + "/" + instance_id, json={"resource_group": "shared"}).is_success
    assert client.patch(MODELS + "/test-image", json={"plans": [PLAN]}).status_code == 422
    assert client.patch(MODELS + "/test-image", json={"comfyui_instance_id": "gpu"}).status_code == 422
    assert {"still", "test-image"} <= {m["id"] for m in client.get("/v1/models").json()["data"]}
    tid = submit(client, IMAGE_PATH, body())
    assert wait(client, tid)["status"] == "completed"
    assert len(comfy.jobs) == 1
    manager = app.state.manager
    group = manager._resource_group(manager.get(tid)["request"])
    assert group == ("gpu", "shared")
    assert manager._resource_group({"backend_id": "gpu", "backend_kind": "tela"}) == group


def test_should_use_each_seed_once_when_replaying_an_image_batch(gateway):
    client, server, app = gateway
    data = body(model="still", n=2, seed=100, output_format="webp")
    tid = submit(client, IMAGE_PATH, data)
    task = wait(client, tid)
    assert task["status"] == "completed", task
    assert [out["seed"] for out in task["outputs"]] == [100, 101]
    assert client.get(task["outputs"][0]["url"]).headers["content-type"] == "image/webp"
    assert client.post(IMAGE_PATH, json=data, headers=KEY).json()["id"] == tid
    requests = [json.loads(req.content) for req in server.posted()]
    assert [req["seed"] for req in requests] == [100, 101]
    assert all(req["model"] == "image.safetensors" and req["n"] == 1 for req in requests)
    row = app.state.manager.get(tid)
    assert SECRET not in str(row) and row["submission_state"] == "published"


def test_should_choose_reference_weights_when_processing_multipart_media(gateway):
    client, server, _ = gateway
    ref = {"type": "image_url", "role": "reference_image", "image_url": {"url": png_data_url(64, 64)}}
    tid = submit(client, data={**VIDEO_REQUEST, "content": [*VIDEO_REQUEST["content"], ref]})
    task = wait(client, tid)
    assert task["status"] == "completed", task
    assert task["outputs"][0]["duration"] == 1.625
    assert b"ref.safetensors" in server.posted()[0].content
    assert b"audio=none" in server.posted()[0].content
    details = client.get("/v1/tasks/" + tid + "/details")
    assert details.status_code == 200 and SECRET not in details.text
    assert details.json()["normalized_request"]["sampling_profile"] == "quick"
    audit = client.get("/admin/tasks/" + tid + "/detail")
    assert audit.json()["tela"]["job_id"] == "remote"
    assert audit.json()["tela"]["state"] == "published"
    assert audit.json()["tela"]["model"] == "ref.safetensors"
    assert "comfyui" not in audit.json() and SECRET not in audit.text


PIXEL = "relayvsr_x2_lightx2v_int8_convrot.safetensors:x2"
LATENT = "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors:3+1:x2"
NATIVE = {**VIDEO["plans"][0], "upscaler": PIXEL, "latent_upscaler": LATENT, "default_upscale": "upscaler"}


def _enable_native(client):
    payload = {"plans": [NATIVE], "config_json": {"media_type": "video", "generation": {"modes": ["text"]}}}
    response = client.patch(MODELS + "/motion", json=payload)
    assert response.is_success, response.text


def test_should_separate_weights_when_discovering_native_upscalers(gateway):
    client, server, _ = gateway
    server.upscalers = [PIXEL.split(":")[0]]
    health = client.get(BACKENDS + "/gpu/health").json()
    assert [row["id"] for row in health["upscalers"]] == server.upscalers
    assert [row["id"] for row in health["models"]] == server.weights
    _enable_native(client)
    response = client.get("/v1/models/motion")
    assert "safetensors" not in response.text
    field = response.json()["parameters_schema"]["properties"]["tela_upscale"]
    assert field["default"] == "upscaler"
    assert set(field["enum"]) == {"off", "upscaler", "latent-upscaler", "standalone"}


@pytest.mark.parametrize("choice,expected", [
    (None, {"upscaler": PIXEL}), ("off", {}), ("upscaler", {"upscaler": PIXEL}),
    ("latent-upscaler", {"latent-upscaler": LATENT}),
])
def test_should_submit_only_the_selected_native_option_when_generating(gateway, choice, expected):
    client, server, _ = gateway
    _enable_native(client)
    data = {**VIDEO_REQUEST, "parameters": {"tela_upscale": choice} if choice else {}}
    assert wait(client, submit(client, data=data))["status"] == "completed"
    sent = json.loads(server.posted()[0].content)
    assert sent["model"] == "fl.safetensors" and sent["prompt"] == "a lake" and sent["steps"] == 4
    assert {k: v for k, v in sent.items() if "upscaler" in k} == expected


def _standalone_request(url):
    return {"model": "motion", "parameters": {"tela_upscale": "standalone"}, "content": [
        {"type": "text", "text": "Upscaler"},
        {"type": "video_url", "role": "reference_video", "video_url": {"url": url, "name": "fox.mp4"}},
    ]}


def test_should_send_only_video_and_upscaler_when_processing_existing_video_on_text_model(gateway):
    client, server, app = gateway
    _enable_native(client)
    tid = submit(client, data=_standalone_request(fake_mp4_data_url()))
    task = wait(client, tid)
    assert task["status"] == "completed", task
    assert not app.state.manager.get(tid)["request"]["context_ir_enabled"]
    sent, = server.posted()
    assert sent.url.path == "/v1/videos" and sent.headers["content-type"].startswith("multipart/form-data")
    assert sent.content.count(b"Content-Disposition:") == 2
    assert b'name="video"' in sent.content and b'name="upscaler"' in sent.content
    assert PIXEL.encode() in sent.content and b"fl.safetensors" not in sent.content
    assert client.get("/v1/models/motion").json()["capabilities"]["modes"] == ["text"]


def test_should_reject_unsupported_combinations_when_configuring_tela_upscaling(gateway):
    client, server, _ = gateway
    for patch in ({"upscaler": "../outside.safetensors"}, {"upscaler": "relayvsr:x2:quant=bad"},
                  {"latent_upscaler": "weights.safetensors:6+2:x2"}, {"latent_upscaler": "weights.safetensors:size=0x0"},
                  {"default_upscale": "upscaler"}, {"default_upscale": "latent-upscaler"}):
        assert client.patch(MODELS + "/motion", json={"plans": [{**VIDEO["plans"][0], **patch}]}).status_code == 422
    assert client.patch(MODELS + "/still", json={"plans": [{**PLAN, "upscaler": PIXEL}]}).status_code == 422
    assert not server.posted()


def test_should_reject_incompatible_media_or_undeclared_options_when_requesting_tela_upscaling(gateway):
    client, server, _ = gateway
    data = _standalone_request(fake_mp4_data_url())
    assert client.post(VIDEO_PATH, json=data, headers=KEY).status_code == 422
    _enable_native(client)
    media = data["content"]
    for patch in ({"parameters": {"tela_upscale": "filename.safetensors"}}, {"parameters": {"upscaler": PIXEL}},
                  {"content": media[:1]}, {"content": [*media, media[1]]}, {"context_ir": True},
                  {"duration": 2}, {"resolution": "2K"}, {"sampling_profile": "quick"}, {"seed": 77}):
        assert client.post(VIDEO_PATH, json={**data, **patch}, headers=KEY).status_code == 422
    assert not server.posted()


def test_should_resume_original_job_when_retrying_a_failed_download(gateway):
    client, server, app = gateway
    server.broken_download = True
    tid = submit(client)
    assert wait(client, tid)["error"]["code"] == "TELA_DOWNLOAD_FAILED"
    assert app.state.manager.get(tid)["upstream_job_id"] == "remote"
    url = "/v1/tasks/" + tid + "/retry"
    assert client.post(url, json={"refresh_media_understanding": True}).status_code == 409
    server.broken_download = False
    assert client.post(url).is_success
    assert wait(client, tid)["status"] == "completed"
    assert len(server.posted()) == 1
    assert json.loads(server.posted()[0].content)["model"] == "fl.safetensors"


def test_should_refuse_replay_when_submission_response_is_lost(gateway):
    client, server, _ = gateway
    server.disconnect = True
    tid = submit(client)
    task = wait(client, tid)
    assert task["error"]["code"] == "UPSTREAM_SUBMISSION_UNKNOWN" and not task["error"]["retryable"]
    assert SECRET not in str(task)
    assert client.post("/v1/tasks/" + tid + "/retry").status_code == 409
    assert len(server.posted()) == 1


def test_should_target_only_the_active_job_when_cancelling(gateway):
    client, server, _ = gateway
    server.status = "in_progress"
    tid = submit(client)
    url = "/v1/tasks/" + tid
    for _ in range(100):
        if client.get(url).json()["progress"] == 47:
            break
        time.sleep(0.02)
    assert client.post(url + "/cancel").json()["status"] == "cancelled"
    assert [r.url.path for r in server.requests if r.method == "DELETE"] == ["/v1/videos/remote"]


def test_should_avoid_submitting_when_model_parameters_are_invalid(gateway):
    client, server, _ = gateway
    for override in ({"seed": 0}, {"sampling_profile": "wrong"}, {"workflow_id": "missing"}):
        response = client.post(VIDEO_PATH, json={**VIDEO_REQUEST, **override}, headers=KEY)
        assert response.status_code == 422, response.text
    assert not server.posted()


def test_should_resume_same_upstream_id_when_gateway_restarts_mid_render(tmp_path, monkeypatch):
    async def probe(path):
        return {"width": 608, "height": 352, "duration": 2.3}

    monkeypatch.setattr("comfyui2api.generation.tela.probe_video_info", probe)
    settings = replace(make_settings(tmp_path), seed_comfyui_models=False, poll_seconds=0.02)
    server = Server()
    server.status = "in_progress"
    with TestClient(create_app(settings, httpx.MockTransport(server))) as client:
        assert client.post(BACKENDS, json=BACKEND).is_success
        assert client.post(MODELS, json=VIDEO).is_success
        tid = submit(client)
        for _ in range(100):
            if client.get("/v1/tasks/" + tid).json()["progress"] == 47:
                break
            time.sleep(0.02)
        assert client.app.state.manager.get(tid)["upstream_job_id"] == "remote"
    server.status = "completed"
    with TestClient(create_app(settings, httpx.MockTransport(server))) as client:
        task = wait(client, tid)
        assert task["status"] == "completed", task
        assert task["outputs"][0]["duration"] == 2.3
        assert client.app.state.manager.get(tid)["upstream_job_id"] == "remote"
        assert len(server.posted()) == 1


def test_should_keep_unconfirmed_jobs_blocked_when_reopening_the_database(tmp_path):
    settings = replace(make_settings(tmp_path), seed_comfyui_models=False)
    server = Server()
    server.disconnect = True
    with TestClient(create_app(settings, httpx.MockTransport(server))) as client:
        assert client.post(BACKENDS, json=BACKEND).is_success
        assert client.post(MODELS, json=VIDEO).is_success
        tid = submit(client)
        assert wait(client, tid)["status"] == "failed"
        # The last durable write before an unexpected termination was the send marker.
        client.app.state.manager.store.update(tid, status="running", submission_state="sending")
    with TestClient(create_app(settings, httpx.MockTransport(server))) as client:
        assert wait(client, tid)["error"]["code"] == "UPSTREAM_SUBMISSION_UNKNOWN"
        assert len(server.posted()) == 1


def test_should_not_contact_another_server_when_recovering_after_an_address_change(gateway):
    client, server, _ = gateway
    server.broken_download = True
    tid = submit(client)
    assert wait(client, tid)["status"] == "failed"
    assert client.patch(BACKENDS + "/gpu", json={"base_url": "http://different"}).is_success
    assert client.post("/v1/tasks/" + tid + "/retry").is_success
    assert wait(client, tid)["error"]["code"] == "TELA_INSTANCE_CHANGED"
    assert len(server.posted()) == 1


def test_should_release_worker_when_stopping_a_synchronous_image_request(gateway):
    client, server, _ = gateway
    server.block_image = True
    tid = submit(client, IMAGE_PATH, body(model="still"))
    for _ in range(100):
        if server.posted():
            break
        time.sleep(0.02)
    assert server.posted()
    task = client.post("/v1/tasks/" + tid + "/cancel").json()
    assert task["status"] == "cancelled"
    assert not [r for r in server.requests if r.method == "DELETE"]
    assert wait(client, submit(client))["status"] == "completed"


def test_should_distinguish_host_memory_when_tela_rejects_video_frames():
    error = job_error({"error": {"message": f"needs host RAM but insufficient headroom {SECRET}"}})
    assert error.code == "TELA_HOST_MEMORY" and SECRET not in str(error)


def test_should_surface_oom_without_private_details_when_tela_reports_a_gpu_failure(gateway):
    client, server, _ = gateway
    server.status = "failed"
    task = wait(client, submit(client))
    assert task["error"]["code"] == "TELA_OUT_OF_MEMORY"
    assert SECRET not in str(task)


@pytest.mark.skipif(not os.environ.get("TELA_E2E_URL"), reason="requires a dedicated Tela server with local H3 weights")
def test_should_render_and_download_real_assets_when_tela_is_available(tmp_path):
    settings = replace(make_settings(tmp_path), seed_comfyui_models=False, poll_seconds=1, task_timeout_seconds=600)
    backend = {**BACKEND, "base_url": os.environ["TELA_E2E_URL"], "token": os.environ.get("TELA_E2E_TOKEN", "")}
    video = os.environ["TELA_E2E_VIDEO_MODEL"]
    image = os.environ["TELA_E2E_IMAGE_MODEL"]
    options = {"sampling_profiles": {"tela-default": {"steps": 4}}}
    with TestClient(create_app(settings)) as client:
        assert client.post(BACKENDS, json=backend).is_success
        cards = client.get(BACKENDS + "/gpu/health").json()
        assert cards["ok"] and {image, video} <= {c["id"] for c in cards["models"]}
        for kind, weight in (("image", image), ("video", video)):
            plan = {**PLAN, **options, "upstream_model": weight}
            if kind == "video":
                plan["sampling_profiles"] = {"tela-default": {"steps": 4, "audio": "none"}}
            config = {"media_type": kind, "generation": {"modes": ["text"]}}
            payload = {"id": kind, "name": kind, "plans": [plan], "config_json": config}
            assert client.post(MODELS, json=payload).is_success
        assert client.get("/readyz").is_success
        prompt = "A single red origami boat gently drifting on a blue lake at sunrise, no people."
        still = body(model="image", width=512, height=512, prompt=prompt, seed=42)
        movie = {**VIDEO_REQUEST, "model": "video", "resolution": "360P", "ratio": "16:9",
                 "content": [{"type": "text", "text": prompt}]}
        _verify_real_artifact(client, VIDEO_PATH, movie, "video/mp4")
        _verify_real_artifact(client, IMAGE_PATH, still, "image/png")


def _verify_real_artifact(client, path, data, mime):
    key = {"Idempotency-Key": "tela-smoke-" + data["model"]}
    task = client.post(path, json=data, headers=key).json()
    assert client.post(path, json=data, headers=key).json()["id"] == task["id"]
    for _ in range(610):
        task = client.get("/v1/tasks/" + task["id"]).json()
        if task["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(1)
    assert task["status"] == "completed", task.get("error")
    output, = task["outputs"]
    assert output["seed"] == 42 and output["mime_type"] == mime
    response = client.get(output["url"])
    assert response.is_success and len(response.content) == output["size_bytes"]
    assert response.content.startswith(b"\x89PNG") if mime == "image/png" else response.content[4:8] == b"ftyp"

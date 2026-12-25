from __future__ import annotations

import base64
from dataclasses import replace
import io
import json
from pathlib import Path
import time

from fastapi.testclient import TestClient
import httpx
import jsonschema
from PIL import Image, PngImagePlugin
import pytest

from media_gateway.main import create_app
from test_gateway import make_settings


class MockComfyMCPBackend:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self.uploads: list[str] = []
        self.block_history = False
        self.fail_next_submit = False

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(
                200,
                json={"system": {"comfyui_version": "0.3.10"}, "devices": [{"name": "RTX", "vram_total": 24000}]},
                request=request,
            )
        if path == "/upload/image":
            self.uploads.append(f"upload-{len(self.uploads) + 1}.png")
            return httpx.Response(
                200,
                json={"name": self.uploads[-1], "subfolder": "mcp-test", "type": "input"},
                request=request,
            )
        if path == "/prompt":
            if self.fail_next_submit:
                self.fail_next_submit = False
                return httpx.Response(500, json={"error": "simulated backend failure"}, request=request)
            data = json.loads(request.content)
            pid = data["prompt_id"]
            self.jobs[pid] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": pid}, request=request)
        if path == "/queue":
            running = [[1, k, {}] for k in self.jobs if k not in self.cancelled] if self.block_history else []
            return httpx.Response(200, json={"queue_running": running, "queue_pending": []}, request=request)
        if path.startswith("/api/jobs/"):
            self.cancelled.append(path.split("/")[3])
            return httpx.Response(200, json={"cancelled": True}, request=request)
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            if self.block_history or pid in self.cancelled or pid not in self.jobs:
                return httpx.Response(200, json={}, request=request)
            graph = self.jobs[pid]
            if "2" in graph and graph["2"].get("class_type") == "SaveImage":
                outputs = {"2": {"images": [{"filename": f"{pid}.png", "subfolder": "", "type": "output"}]}}
            else:
                outputs = {"7": {"videos": [{"filename": f"{pid}.mp4", "subfolder": "", "type": "output"}]}}
            return httpx.Response(
                200,
                json={pid: {"status": {"completed": True, "status_str": "success"}, "outputs": outputs}},
                request=request,
            )
        if path == "/view":
            filename = request.url.params.get("filename", "")
            if filename.endswith(".png"):
                pid = Path(filename).stem
                metadata = PngImagePlugin.PngInfo()
                metadata.add_text("prompt", json.dumps(self.jobs.get(pid, {})))
                buf = io.BytesIO()
                Image.new("RGB", (64, 64), "royalblue").save(buf, format="PNG", pnginfo=metadata)
                return httpx.Response(200, content=buf.getvalue(), headers={"content-type": "image/png"}, request=request)
            return httpx.Response(
                200,
                content=b"\x00\x00\x00\x18ftypmp42fake-video-output",
                headers={"content-type": "video/mp4"},
                request=request,
            )
        if path.startswith("/object_info/"):
            return httpx.Response(200, json={}, request=request)
        return httpx.Response(404, request=request)


@pytest.fixture
def mcp_env(tmp_path: Path):
    backend = MockComfyMCPBackend()
    settings = replace(
        make_settings(tmp_path),
        auth_password="admin-password",
        auth_secret="mcp-test-secret",
        auth_api_key="mcp-secret-api-key",
        poll_seconds=0.5,
        event_poll_seconds=0.1,
    )
    app = create_app(settings, httpx.MockTransport(backend))
    with TestClient(app) as client:
        image_graph = {
            "1": {"class_type": "EmptyImage", "inputs": {"width": 64, "height": 64, "prompt": "", "seed": 0}},
            "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "mcp"}},
        }
        image_model = {
            "id": "mcp-test-image",
            "name": "MCP Test Image",
            "enabled": True,
            "context_ir_enabled": False,
            "config_json": {
                "media_type": "image",
                "generation": {
                    "modes": ["text", "reference"],
                    "max_images": 2,
                    "resolutions": ["custom"],
                    "custom_dimensions": {"min": 16, "max": 1024, "step": 16},
                    "defaults": {"mode": "text", "resolution": "custom", "ratio": "1:1"},
                },
            },
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "api_json": image_graph,
                    "comfyui_url": "http://mock-comfy",
                    "output_node_id": "2",
                    "input_bindings": [
                        {"key": "seed", "node_id": "1", "field": "seed"},
                        {"key": "prompt", "node_id": "1", "field": "prompt"},
                        {"key": "width", "node_id": "1", "field": "width"},
                        {"key": "height", "node_id": "1", "field": "height"},
                    ],
                    "enabled": True,
                }
            ],
        }
        app.state.admin.upsert("video_models", image_model)
        yield client, backend, app


def _auth_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"Authorization": "Bearer mcp-secret-api-key"}
    if extra:
        headers.update(extra)
    return headers


def _rpc(client: TestClient, method: str, params: dict | None = None, *, req_id: int | None = 1, headers: dict[str, str] | None = None):
    payload: dict = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        payload["params"] = params
    if req_id is not None:
        payload["id"] = req_id
    return client.post("/mcp", json=payload, headers=_auth_headers(headers))


def test_mcp_auth_lifecycle_and_session_management(mcp_env):
    client, _, _ = mcp_env

    # Auth required across all MCP endpoints
    unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert unauth.status_code == 401
    assert unauth.headers.get("www-authenticate") == "Bearer"
    assert client.get("/mcp").status_code == 401
    assert client.delete("/mcp").status_code == 401
    assert client.get("/mcp/sse").status_code == 401

    # X-API-Key also works; GET /mcp returns 405 per Streamable HTTP spec
    assert client.get("/mcp", headers={"X-API-Key": "mcp-secret-api-key"}).status_code == 405
    assert client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"X-API-Key": "mcp-secret-api-key"}).status_code == 200

    # Unsupported protocol header rejected cleanly
    bad_ver = _rpc(client, "ping", headers={"MCP-Protocol-Version": "1999-01-01"})
    assert bad_ver.status_code == 400

    # Initialize & session lifecycle
    init_resp = _rpc(
        client,
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1.0"}},
    )
    assert init_resp.status_code == 200
    sid = init_resp.headers.get("mcp-session-id")
    assert sid
    init_body = init_resp.json()["result"]
    assert init_body["protocolVersion"] == "2025-06-18"
    assert init_body["serverInfo"]["name"] == "comfyui2api"
    assert "tools" in init_body["capabilities"]

    # Notification returns 202 empty body
    notif = _rpc(client, "notifications/initialized", req_id=None, headers={"Mcp-Session-Id": sid})
    assert notif.status_code == 202
    assert notif.content == b""

    # Tools list schemas are valid JSON Schema 2020-12
    tools_resp = _rpc(client, "tools/list", headers={"Mcp-Session-Id": sid})
    assert tools_resp.status_code == 200
    tools = tools_resp.json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "check_health",
        "list_models",
        "get_model",
        "generate_image",
        "generate_video",
        "get_task",
        "wait_for_task",
        "get_task_details",
        "list_tasks",
        "cancel_task",
        "retry_task",
    }
    for tool in tools:
        jsonschema.Draft202012Validator.check_schema(tool["inputSchema"])

    # Unknown pre-restart session ID is adopted transparently
    adopted = _rpc(client, "ping", headers={"Mcp-Session-Id": "pre-restart-session-id"})
    assert adopted.status_code == 200

    # Explicit DELETE terminates session -> subsequent calls get 404
    deleted = client.delete("/mcp", headers=_auth_headers({"Mcp-Session-Id": sid}))
    assert deleted.status_code == 204
    after_delete = _rpc(client, "ping", headers={"Mcp-Session-Id": sid})
    assert after_delete.status_code == 404

    # /mcp routes do not pollute /openapi.json
    openapi_paths = client.get("/openapi.json").json()["paths"]
    assert not any(p.startswith("/mcp") for p in openapi_paths)


def test_mcp_models_health_and_resources(mcp_env):
    client, _, _ = mcp_env

    health = _rpc(client, "tools/call", {"name": "check_health", "arguments": {"include_instances": True}}).json()["result"]
    assert health["isError"] is False
    assert health["structuredContent"]["status"] == "ready"

    models_res = _rpc(client, "tools/call", {"name": "list_models", "arguments": {"type": "image"}}).json()["result"]
    assert models_res["isError"] is False
    image_ids = [m["id"] for m in models_res["structuredContent"]["data"]]
    assert "mcp-test-image" in image_ids

    model_detail = _rpc(client, "tools/call", {"name": "get_model", "arguments": {"model_id": "mcp-test-image"}}).json()["result"]
    assert model_detail["isError"] is False
    assert model_detail["structuredContent"]["type"] == "image"

    missing = _rpc(client, "tools/call", {"name": "get_model", "arguments": {"model_id": "does-not-exist"}}).json()["result"]
    assert missing["isError"] is True
    assert missing["structuredContent"]["error"]["code"] == "MODEL_NOT_FOUND"

    # Resources list & read
    res_list = _rpc(client, "resources/list").json()["result"]["resources"]
    assert any(r["uri"] == "comfyui2api://models" for r in res_list)
    read_models = _rpc(client, "resources/read", {"uri": "comfyui2api://models"}).json()["result"]["contents"]
    assert json.loads(read_models[0]["text"])["object"] == "list"
    read_one = _rpc(client, "resources/read", {"uri": "comfyui2api://models/mcp-test-image"}).json()["result"]["contents"]
    assert json.loads(read_one[0]["text"])["id"] == "mcp-test-image"


def test_mcp_generate_image_previews_idempotency_and_video_chaining(mcp_env):
    client, backend, _ = mcp_env

    # 1. Generate image with forwarded HTTPS origin & thumbnail preview
    fwd_headers = {
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "comfyui2api.work.tailnet.ts.net",
    }
    gen_resp = _rpc(
        client,
        "tools/call",
        {
            "name": "generate_image",
            "arguments": {
                "model": "mcp-test-image",
                "prompt": "cyberpunk lantern alley",
                "resolution": "custom",
                "width": 64,
                "height": 64,
                "idempotency_key": "mcp-idem-1",
                "include_preview": "thumbnail",
                "metadata": {"session_id": "mcp-sess-1"},
            },
        },
        headers=fwd_headers,
    ).json()["result"]
    assert gen_resp["isError"] is False
    structured = gen_resp["structuredContent"]
    assert structured["idempotency_replayed"] is False
    task = structured["task"]
    assert task["status"] == "completed"
    output = task["outputs"][0]
    assert output["full_url"].startswith("https://comfyui2api.work.tailnet.ts.net/v1/tasks/")
    assert output["download_url"].endswith("?download=true")

    # Inline ImageContent thumbnail was returned
    image_blocks = [c for c in gen_resp["content"] if c["type"] == "image"]
    assert len(image_blocks) == 1
    assert image_blocks[0]["mimeType"] == "image/jpeg"
    decoded_thumb = Image.open(io.BytesIO(base64.b64decode(image_blocks[0]["data"])))
    assert decoded_thumb.size == (160, 160)

    # Full preview mode returns original 64x64 PNG
    get_full = _rpc(
        client,
        "tools/call",
        {"name": "get_task", "arguments": {"task_id": task["id"], "include_preview": "full"}},
    ).json()["result"]
    full_blocks = [c for c in get_full["content"] if c["type"] == "image"]
    assert len(full_blocks) == 1
    assert full_blocks[0]["mimeType"] == "image/png"
    assert Image.open(io.BytesIO(base64.b64decode(full_blocks[0]["data"]))).size == (64, 64)

    # Idempotency replay returns same task_id; mismatched prompt with same key returns IDEMPOTENCY_CONFLICT
    replay = _rpc(
        client,
        "tools/call",
        {
            "name": "generate_image",
            "arguments": {
                "model": "mcp-test-image",
                "prompt": "cyberpunk lantern alley",
                "resolution": "custom",
                "width": 64,
                "height": 64,
                "idempotency_key": "mcp-idem-1",
                "include_preview": "none",
                "metadata": {"session_id": "mcp-sess-1"},
            },
        },
        headers=fwd_headers,
    ).json()["result"]
    assert replay["isError"] is False
    assert replay["structuredContent"]["idempotency_replayed"] is True
    assert replay["structuredContent"]["task"]["id"] == task["id"]
    assert not any(c["type"] == "image" for c in replay["content"])

    conflict = _rpc(
        client,
        "tools/call",
        {
            "name": "generate_image",
            "arguments": {
                "model": "mcp-test-image",
                "prompt": "different prompt",
                "resolution": "custom",
                "width": 64,
                "height": 64,
                "idempotency_key": "mcp-idem-1",
            },
        },
    ).json()["result"]
    assert conflict["isError"] is True
    assert conflict["structuredContent"]["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # 2. Chain relative output path directly into generate_video (with auth enabled -> zero-loopback local resolution!)
    video_resp = _rpc(
        client,
        "tools/call",
        {
            "name": "generate_video",
            "arguments": {
                "model": "minimaxh3",
                "prompt": "camera slowly pushes in toward the glowing lantern",
                "first_frame": output["url"],
                "duration": 1,
                "context_ir": False,
                "include_preview": "thumbnail",
            },
        },
    ).json()["result"]
    assert video_resp["isError"] is False, video_resp
    vtask = video_resp["structuredContent"]["task"]
    assert vtask["status"] == "completed"
    assert vtask["outputs"][0]["type"] == "video"
    assert len(backend.uploads) == 1

    # Check task details & list_tasks filtering
    details = _rpc(client, "tools/call", {"name": "get_task_details", "arguments": {"task_id": vtask["id"]}}).json()["result"]
    assert details["isError"] is False
    assert details["structuredContent"]["inputs"][0]["role"] == "first_frame"

    listed = _rpc(client, "tools/call", {"name": "list_tasks", "arguments": {"session_id": "mcp-sess-1"}}).json()["result"]
    assert len(listed["structuredContent"]["data"]) == 1
    assert listed["structuredContent"]["data"][0]["id"] == task["id"]


def test_mcp_sse_progress_async_cancel_retry_and_validation(mcp_env):
    client, backend, _ = mcp_env

    # 1. SSE progress streaming when progressToken and Accept: text/event-stream are sent
    sse_resp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {
                "name": "generate_image",
                "arguments": {
                    "model": "mcp-test-image",
                    "prompt": "streaming progress test",
                    "resolution": "custom",
                    "width": 64,
                    "height": 64,
                    "include_preview": "none",
                },
                "_meta": {"progressToken": "tok-99"},
            },
        },
        headers=_auth_headers({"Accept": "application/json, text/event-stream"}),
    )
    assert sse_resp.status_code == 200
    assert sse_resp.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line[len("data: "):])
        for line in sse_resp.text.splitlines()
        if line.startswith("data: ")
    ]
    assert any(e.get("method") == "notifications/progress" and e["params"]["progressToken"] == "tok-99" for e in events)
    final_msg = next(e for e in events if e.get("id") == 99)
    assert final_msg["result"]["structuredContent"]["task"]["status"] == "completed"

    # 2. Async submit (wait=False) + cancel_task
    backend.block_history = True
    async_submit = _rpc(
        client,
        "tools/call",
        {
            "name": "generate_image",
            "arguments": {
                "model": "mcp-test-image",
                "prompt": "long running job",
                "resolution": "custom",
                "width": 64,
                "height": 64,
                "wait": False,
            },
        },
    ).json()["result"]
    blocked_tid = async_submit["structuredContent"]["task"]["id"]
    for _ in range(50):
        if len(backend.jobs) >= 2:
            break
        time.sleep(0.02)
    cancelled = _rpc(
        client,
        "tools/call",
        {"name": "cancel_task", "arguments": {"task_id": blocked_tid, "reason": "agent_abort"}},
    ).json()["result"]
    assert cancelled["isError"] is False
    assert cancelled["structuredContent"]["task"]["status"] == "cancelled"
    backend.block_history = False

    # 3. Failed submit + retry_task recovery
    backend.fail_next_submit = True
    failed_res = _rpc(
        client,
        "tools/call",
        {
            "name": "generate_image",
            "arguments": {
                "model": "mcp-test-image",
                "prompt": "transient failure job",
                "resolution": "custom",
                "width": 64,
                "height": 64,
                "wait": True,
            },
        },
    ).json()["result"]
    assert failed_res["isError"] is True
    failed_tid = failed_res["structuredContent"]["task"]["id"]
    assert failed_res["structuredContent"]["task"]["status"] == "failed"

    retried = _rpc(
        client,
        "tools/call",
        {"name": "retry_task", "arguments": {"task_id": failed_tid, "wait": True, "include_preview": "none"}},
    ).json()["result"]
    assert retried["isError"] is False, retried
    assert retried["structuredContent"]["task"]["status"] == "completed"

    # Retrying an already completed task returns TASK_NOT_RETRYABLE
    retry_again = _rpc(
        client,
        "tools/call",
        {"name": "retry_task", "arguments": {"task_id": failed_tid}},
    ).json()["result"]
    assert retry_again["isError"] is True
    assert retry_again["structuredContent"]["error"]["code"] == "TASK_NOT_RETRYABLE"

    # 4. Unknown argument typo rejected & invalid base64 payload never echoed back
    typo = _rpc(
        client,
        "tools/call",
        {"name": "generate_image", "arguments": {"model": "mcp-test-image", "prompt": "x", "aspect_ratio": "16:9"}},
    ).json()["result"]
    assert typo["isError"] is True
    assert "aspect_ratio" in typo["structuredContent"]["error"]["message"]

    secret_marker = "SUPER_LARGE_INLINE_MARKER_DO_NOT_ECHO"
    bad_media = _rpc(
        client,
        "tools/call",
        {
            "name": "generate_image",
            "arguments": {
                "model": "mcp-test-image",
                "prompt": "x",
                "images": [f"invalid://{secret_marker}"],
            },
        },
    ).json()["result"]
    assert bad_media["isError"] is True
    assert secret_marker not in json.dumps(bad_media)


def test_mcp_legacy_sse_transport(mcp_env):
    client, _, app = mcp_env

    async def _exercise_legacy_sse() -> None:
        import asyncio

        recv_q: asyncio.Queue[dict] = asyncio.Queue()
        sent_q: asyncio.Queue[dict] = asyncio.Queue()
        await recv_q.put({"type": "http.request", "body": b"", "more_body": False})

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/mcp/sse",
            "raw_path": b"/mcp/sse",
            "query_string": b"",
            "headers": [(b"authorization", b"Bearer mcp-secret-api-key")],
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }

        sse_task = asyncio.create_task(app(scope, recv_q.get, sent_q.put))
        try:
            start_msg = await asyncio.wait_for(sent_q.get(), timeout=3.0)
            assert start_msg["type"] == "http.response.start"
            assert start_msg["status"] == 200

            first_chunk = await asyncio.wait_for(sent_q.get(), timeout=3.0)
            text = first_chunk["body"].decode("utf-8")
            assert text.startswith("event: endpoint\ndata: /mcp/messages?session_id=")
            post_url = text.splitlines()[1][len("data: "):]
            session_id = post_url.split("session_id=", 1)[1]

            # Submit JSON-RPC request via POST /mcp/messages while SSE stream is live
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as aclient:
                posted = await aclient.post(
                    post_url,
                    json={"jsonrpc": "2.0", "id": 7, "method": "tools/list"},
                    headers=_auth_headers(),
                )
                assert posted.status_code == 202

                missing = await aclient.post(
                    "/mcp/messages?session_id=nonexistent",
                    json={"jsonrpc": "2.0", "id": 8, "method": "ping"},
                    headers=_auth_headers(),
                )
                assert missing.status_code == 404

            second_chunk = await asyncio.wait_for(sent_q.get(), timeout=3.0)
            msg_lines = second_chunk["body"].decode("utf-8").splitlines()
            assert msg_lines[0] == "event: message"
            payload = json.loads(msg_lines[1][len("data: "):])
            assert payload["id"] == 7
            assert len(payload["result"]["tools"]) == 11

            # Terminate SSE session via DELETE /mcp and confirm stream closes cleanly
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as aclient:
                del_resp = await aclient.delete("/mcp", headers=_auth_headers({"Mcp-Session-Id": session_id}))
                assert del_resp.status_code == 204

            end_chunk = await asyncio.wait_for(sent_q.get(), timeout=3.0)
            assert end_chunk["type"] == "http.response.body"
            assert end_chunk.get("more_body", False) is False
            await asyncio.wait_for(sse_task, timeout=3.0)
        finally:
            if not sse_task.done():
                sse_task.cancel()
                await asyncio.gather(sse_task, return_exceptions=True)

    client.portal.call(_exercise_legacy_sse)


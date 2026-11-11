from __future__ import annotations

import asyncio
import base64
import json
import io
from PIL import Image
import sqlite3
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path

import httpx

from media_gateway.admin_store import AdminStore
from media_gateway.comfy import ComfyUIClient
from media_gateway.config import Settings
from media_gateway.main import create_app
from media_gateway.llm import OpenAICompatibleClient
from media_gateway.models import VideoRequest, normalize_video_request
from media_gateway.storage import TaskStore
from media_gateway.tasks import TaskManager
from media_gateway.workflow import EXPECTED_TEMPLATE_SHA256, _sha256, build_graph


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "workflow" / "API模板.json"
_image = io.BytesIO()
Image.new("RGB", (64,64), "teal").save(_image, format="PNG")
PNG_BYTES = _image.getvalue()


def make_settings(tmp: Path) -> Settings:
    data = tmp / "data"
    return Settings(
        service_name="Media Gateway Test",
        gateway_token="",
        comfyui_base_url="http://mock-comfy",
        comfyui_bearer_token="",
        data_dir=data,
        db_path=data / "tasks.sqlite3",
        workflow_template_path=TEMPLATE,
        comfyui_timeout_seconds=10.0,
        task_timeout_seconds=30.0,
        poll_seconds=0.5,
        worker_count=1,
        output_node_id="7",
        default_model="minimax-h3-easy-unified-v1",
        default_acceleration="h3-larry6",
        max_media_bytes=8 * 1024 * 1024,
        localai_base_url="http://mock-localai/v1",
        localai_api_key="",
        localai_model="mock-local-model",
        spark_base_url="http://mock-spark/v1",
        spark_api_key="",
        spark_model="mock-spark-model",
        frontend_dir=tmp / "frontend",
    )


class MockComfy:
    def __init__(self) -> None:
        self.prompt_id = ""
        self.history_calls = 0
        self.uploads: list[dict] = []
        self.prompt_submissions = 0
        self.cancel_calls: list[str] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/upload/image":
            self.uploads.append({"body": request.content})
            return httpx.Response(
                200,
                json={"name": f"upload-{len(self.uploads)}.bin", "subfolder": "mock-input", "type": "input"},
                request=request,
            )
        if request.method == "POST" and path == "/prompt":
            self.prompt_submissions += 1
            payload = json.loads(request.content.decode("utf-8"))
            self.prompt_id = str(payload["prompt_id"])
            graph = payload["prompt"]
            assert graph["3"]["inputs"]["mode"] == "reference"
            assert graph["7"]["class_type"] == "SaveVideo"
            return httpx.Response(200, json={"prompt_id": self.prompt_id, "node_errors": {}}, request=request)
        if request.method == "POST" and path.startswith("/api/jobs/") and path.endswith("/cancel"):
            parts = path.strip("/").split("/")
            assert len(parts) == 4 and parts[0:2] == ["api", "jobs"] and parts[3] == "cancel"
            self.cancel_calls.append(parts[2])
            return httpx.Response(200, json={"cancelled": True}, request=request)
        if request.method == "GET" and path.startswith("/history/"):
            self.history_calls += 1
            if self.history_calls == 1:
                return httpx.Response(200, json={}, request=request)
            return httpx.Response(
                200,
                json={
                    self.prompt_id: {
                        "status": {"status_str": "success", "completed": True},
                        "outputs": {"7": {"videos": [{"filename": "result.mp4", "subfolder": "mock-output", "type": "output"}]}},
                    }
                },
                request=request,
            )
        if request.method == "GET" and path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        if request.method == "GET" and path == "/view":
            return httpx.Response(200, content=b"MOCK-MP4", headers={"content-type": "video/mp4"}, request=request)
        if request.method == "GET" and path == "/system_stats":
            return httpx.Response(200, json={"system": {"comfyui_version": "mock"}}, request=request)
        return httpx.Response(404, json={"error": "not found"}, request=request)


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_existing_task_store_schema_gains_cancel_columns(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            settings = make_settings(Path(raw))
            settings.db_path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(settings.db_path)
            try:
                connection.execute(
                    """
                    CREATE TABLE tasks (
                        id TEXT PRIMARY KEY, object TEXT NOT NULL, status TEXT NOT NULL,
                        progress INTEGER NOT NULL DEFAULT 0, model TEXT NOT NULL,
                        prompt TEXT NOT NULL, seconds REAL NOT NULL, request_json TEXT NOT NULL,
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, started_at TEXT,
                        completed_at TEXT, comfy_prompt_id TEXT, output_json TEXT,
                        video_path TEXT, error_code TEXT, error_message TEXT, stage TEXT
                    )
                    """
                )
                connection.commit()
            finally:
                connection.close()
            store = TaskStore(settings.db_path)
            store.open()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="schema migration test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_schema_migration", request)
                cancelled, changed = store.request_cancel(row["id"], "test")
                self.assertTrue(changed)
                self.assertEqual(cancelled["status"], "cancelling")
                self.assertIsNotNone(cancelled["cancellation"])
            finally:
                store.close()

    def test_video_model_workflow_cardinality_and_selection(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            admin = AdminStore(settings.db_path)
            admin.open()
            try:
                admin.connection.execute(
                    "UPDATE llm_providers SET kind = 'openai_compatible' WHERE id = ?",
                    ("local-huihui-qwen38-q6",),
                )
                admin.connection.commit()
                admin.seed_defaults(settings)
                local_provider = admin.get_with_secrets("llm_providers", "local-huihui-qwen38-q6")
                self.assertEqual(local_provider["kind"], "local")

                workflows = [
                    {
                        "id": "local-workflow",
                        "name": "本地图",
                        "path": str(TEMPLATE),
                        "comfyui_url": "http://local-comfy",
                        "output_node_id": "7",
                        "enabled": True,
                    },
                    {
                        "id": "remote-workflow",
                        "name": "远端图",
                        "path": str(TEMPLATE),
                        "comfyui_url": "http://remote-comfy",
                        "output_node_id": "9",
                        "enabled": True,
                    },
                ]
                base = {
                    "name": "可配置 H3",
                    "description": "workflow cardinality test",
                    "workflows_json": workflows,
                    "context_ir_enabled": False,
                    "enabled": True,
                }
                with self.assertRaisesRegex(ValueError, "关闭 Context IR 的生成模型只能配置一个"):
                    admin.upsert("video_models", base, "workflow-cardinality")

                admin.migrate_guides()
                saved = admin.upsert(
                    "video_models",
                    {**base, "context_ir_enabled": True, "ir_provider_id": "local-huihui-qwen38-q6", "config_json": {"guide_id": "minimax-h3"}},
                    "workflow-cardinality",
                )
                self.assertEqual([item["id"] for item in saved["workflows"]], ["local-workflow", "remote-workflow"])
                profile = admin.get_with_secrets("video_models", "workflow-cardinality")
                self.assertIsNotNone(profile)
                normalized = normalize_video_request(
                    VideoRequest(
                        model="workflow-cardinality",
                        prompt="  <Video 1> 保持原始 H3 提示词  ",
                        duration=15,
                        mode="text",
                        workflowId="remote-workflow",
                    ),
                    settings,
                    profile,
                )
                self.assertEqual(normalized["prompt"], "<Video 1> 保持原始 H3 提示词")
                self.assertEqual(normalized["workflow_id"], "remote-workflow")
                self.assertEqual(normalized["workflow_template_path"], str(TEMPLATE))
                self.assertEqual(normalized["comfyui_url"], "http://remote-comfy")
            finally:
                admin.close()

    def test_pasted_api_json_validates_bindings_and_output(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            admin = AdminStore(settings.db_path)
            admin.open()
            try:
                graph = {
                    "1": {"class_type": "PromptNode", "inputs": {"text": ""}},
                    "2": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "media-gateway"}},
                }
                saved = admin.upsert(
                    "video_models",
                    {
                        "name": "粘贴 JSON",
                        "description": "api json",
                        "context_ir_enabled": False,
                        "enabled": True,
                        "workflows": [{
                            "id": "pasted",
                            "name": "粘贴图",
                            "api_json": json.dumps(graph),
                            "input_bindings": [{"key": "prompt", "label": "提示词", "node_id": "1", "field": "text"}],
                            "output_node_id": "2",
                            "comfyui_url": "http://mock-comfy",
                            "enabled": True,
                        }],
                    },
                    "pasted-json",
                )
                self.assertEqual(json.loads(saved["workflows"][0]["api_json"]), graph)
                self.assertEqual(saved["workflows"][0]["input_bindings"][0]["node_id"], "1")
                self.assertEqual(saved["workflows"][0]["output_node_id"], "2")
                with self.assertRaisesRegex(ValueError, "输入字段不存在"):
                    admin.upsert(
                        "video_models",
                        {"workflows": [{
                            "id": "pasted",
                            "api_json": json.dumps(graph),
                            "input_bindings": [{"key": "prompt", "node_id": "1", "field": "missing"}],
                            "output_node_id": "2",
                            "enabled": True,
                        }]},
                        "pasted-json",
                    )
            finally:
                admin.close()

    def test_custom_h3_api_json_keeps_keyframe_compatibility(self) -> None:
        graph_text = TEMPLATE.read_text(encoding="utf-8")
        graph, metadata = build_graph(
            TEMPLATE,
            api_json=graph_text,
            input_bindings=[],
            request={
                "prompt": "custom api graph",
                "seconds": 15,
                "mode": "image",
                "keyframe_role": "first",
                "resolution": "360P",
                "ratio": "16:9",
                "seed": 23,
                "acceleration": "h3-larry6",
                "ref_image_size": "match",
                "output_node_id": "7",
            },
            uploaded_media={"images": [{"filename": "first.png"}, {"filename": "last.png"}], "videos": [], "audios": []},
            task_id="custom_api",
        )
        self.assertEqual(metadata["workflow_source"], "api_json")
        self.assertEqual(graph["3"]["inputs"]["mode"], "image")
        self.assertEqual(graph["40"]["inputs"]["fl2va_model"], ["13", 0])
        self.assertNotIn("ref2va_model", graph["40"]["inputs"])

    def test_frozen_template_and_profiles(self) -> None:
        self.assertEqual(_sha256(TEMPLATE), EXPECTED_TEMPLATE_SHA256)
        request = {
            "prompt": "reference test",
            "seconds": 5,
            "mode": "reference",
            "resolution": "480P",
            "ratio": "16:9",
            "seed": 17,
            "acceleration": "h3-larry6",
            "ref_image_size": "match",
        }
        media = {"images": [{"filename": "input/ref.png"}], "videos": [], "audios": []}
        graph, metadata = build_graph(TEMPLATE, request=request, uploaded_media=media, task_id="vid_test")
        self.assertEqual(graph["58"]["inputs"]["steps"], 6)
        self.assertIn("45", graph)
        self.assertEqual(json.loads(graph["2"]["inputs"]["media_state"]), media)
        self.assertEqual(metadata["width"], 864)
        self.assertEqual(metadata["height"], 480)

        native_graph, _ = build_graph(
            TEMPLATE,
            request={**request, "acceleration": "h3-native25"},
            uploaded_media=media,
            task_id="vid_test_25",
        )
        self.assertNotIn("45", native_graph)
        self.assertEqual(native_graph["48"]["class_type"], "KSamplerSelect")
        self.assertEqual(native_graph["58"]["inputs"]["steps"], 25)

    def test_first_last_frame_graph_and_integer_durations(self) -> None:
        frame_request = {
            "prompt": "first and last frame test",
            "seconds": 15,
            "mode": "image",
            "keyframe_role": "first",
            "resolution": "360P",
            "ratio": "16:9",
            "seed": 19,
            "acceleration": "h3-larry6",
            "ref_image_size": "match",
        }
        media = {
            "images": [{"filename": "input/first.png"}, {"filename": "input/last.png"}],
            "videos": [],
            "audios": [],
        }
        graph, metadata = build_graph(TEMPLATE, request=frame_request, uploaded_media=media, task_id="vid_frames")
        self.assertEqual(graph["3"]["inputs"]["mode"], "image")
        self.assertEqual(graph["13"]["class_type"], "UNETLoader")
        self.assertEqual(graph["13"]["inputs"]["unet_name"], "minimax_h3_fl2va_pruned_int8_convrot.safetensors")
        self.assertEqual(graph["40"]["inputs"]["fl2va_model"], ["13", 0])
        self.assertNotIn("ref2va_model", graph["40"]["inputs"])
        self.assertEqual(metadata["seconds"], 15)
        with self.assertRaisesRegex(ValueError, "整数秒"):
            normalize_video_request(
                VideoRequest(
                    model="minimax-h3-easy-unified-v1",
                    prompt="bad duration",
                    duration=1.5,
                    mode="text",
                ),
                make_settings(Path(tempfile.gettempdir())),
            )

    async def test_mock_comfy_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            transport = httpx.MockTransport(mock)
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=transport)
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="a reference video test",
                        duration=1,
                        ratio="16:9",
                        resolution="480P",
                        mode="reference",
                        images=[{"type": "base64", "data": base64.b64encode(PNG_BYTES).decode(), "mimeType": "image/png"}],
                    ),
                    settings,
                )
                row = await manager.create(request)
                task_id = row["id"]
                deadline = asyncio.get_running_loop().time() + 10
                while asyncio.get_running_loop().time() < deadline:
                    current = manager.get(task_id)
                    if current and current["status"] in {"completed", "failed"}:
                        break
                    await asyncio.sleep(0.05)
                current = manager.get(task_id)
                self.assertIsNotNone(current)
                self.assertEqual(current["status"], "completed")
                self.assertTrue(current["comfy_prompt_id"])
                self.assertEqual(Path(current["video_path"]).read_bytes(), b"MOCK-MP4")
                self.assertGreaterEqual(len(mock.uploads), 1)
            finally:
                await manager.stop()

    async def test_http_api_and_content(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            app = create_app(settings, comfy_transport=httpx.MockTransport(mock))
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
                    response = await client.post(
                        "/v1/videos/generations",
                        headers={"Idempotency-Key": "video-api-test"},
                        json={"model": "minimaxh3", "content": [{"type": "text", "text": "api test"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()}, "role": "reference_image"}], "duration": 1, "resolution": "360P"},
                    )
                    self.assertEqual(response.status_code, 202, response.text)
                    task_id = response.json()["id"]
                    deadline = asyncio.get_running_loop().time() + 10
                    state = None
                    while asyncio.get_running_loop().time() < deadline:
                        state = (await client.get(f"/v1/videos/{task_id}")).json()
                        if state["status"] in {"completed", "failed"}:
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(state["status"], "completed")
                    content = await client.get(f"/v1/videos/{task_id}/content")
                    self.assertEqual(content.status_code, 200)
                    self.assertEqual(content.content, b"MOCK-MP4")

    async def test_cancel_targets_one_comfy_job_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="cancel target test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_cancel_target", request)
                prompt_id = str(uuid.uuid4())
                store.update(
                    row["id"],
                    status="in_progress",
                    comfy_prompt_id=prompt_id,
                    stage="polling",
                )
                first = await manager.cancel(row["id"])
                second = await manager.cancel(row["id"])
                self.assertEqual(first["status"], "cancelled")
                self.assertEqual(second["status"], "cancelled")
                self.assertEqual(mock.cancel_calls, [prompt_id])
                self.assertEqual(second["cancellation"]["comfyui"]["state"], "confirmed")
            finally:
                await manager.stop()

    async def test_cancelled_queued_task_is_not_submitted(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="queued cancel test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_queued_cancel", request)
                await manager.cancel(row["id"])
                await manager._process(row["id"])
                self.assertEqual(mock.prompt_submissions, 0)
                self.assertEqual(manager.get(row["id"])["status"], "cancelled")
            finally:
                await manager.stop()

    async def test_event_stream_disconnect_never_cancels_task(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = replace(
                make_settings(tmp),
                event_poll_seconds=0.01,
                disconnect_cancel_grace_seconds=0.03,
            )
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = ComfyUIClient(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="stream cancel test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = store.create("vid_stream_cancel", request)
                prompt_id = str(uuid.uuid4())
                store.update(
                    row["id"],
                    status="in_progress",
                    comfy_prompt_id=prompt_id,
                    stage="polling",
                )
                stream = manager.watch(row["id"], cancel_on_disconnect=True)
                first = await anext(stream)
                self.assertEqual(first["status"], "in_progress")
                await stream.aclose()
                await asyncio.sleep(.05)
                self.assertEqual(manager.get(row["id"])["status"], "in_progress")
                self.assertEqual(mock.cancel_calls, [])
            finally:
                await manager.stop()

    async def test_cancel_during_submit_cancels_the_prompt_id_returned_later(self) -> None:
        class BlockingSubmitComfy(ComfyUIClient):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.submit_started = asyncio.Event()
                self.release_submit = asyncio.Event()
                self.generated_prompt_id = str(uuid.uuid4())

            async def submit(self, graph, prompt_id):
                self.submit_started.set()
                await self.release_submit.wait()
                return self.generated_prompt_id

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            store = TaskStore(settings.db_path)
            comfy = BlockingSubmitComfy(settings, transport=httpx.MockTransport(mock))
            manager = TaskManager(settings, store, comfy)
            await manager.start()
            try:
                request = normalize_video_request(
                    VideoRequest(
                        model="minimax-h3-easy-unified-v1",
                        prompt="submit race cancel test",
                        duration=1,
                        mode="text",
                    ),
                    settings,
                )
                row = await manager.create(request)
                await asyncio.wait_for(comfy.submit_started.wait(), timeout=2)
                cancel_task = asyncio.create_task(manager.cancel(row["id"]))
                await asyncio.sleep(.01)
                comfy.release_submit.set()
                cancelled = await asyncio.wait_for(cancel_task, 3)
                self.assertEqual(cancelled["status"], "cancelled")
                deadline = asyncio.get_running_loop().time() + 2
                while asyncio.get_running_loop().time() < deadline:
                    if mock.cancel_calls:
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(mock.cancel_calls, [comfy.generated_prompt_id])
                self.assertEqual(manager.get(row["id"])["status"], "cancelled")
            finally:
                comfy.release_submit.set()
                await manager.stop()

    async def test_openapi_docs_and_toonflow_export(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            settings = make_settings(Path(raw))
            app = create_app(settings, comfy_transport=httpx.MockTransport(MockComfy()))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
                    openapi = await client.get("/openapi.json")
                    self.assertEqual(openapi.status_code, 200)
                    self.assertEqual(openapi.json()["info"]["title"], "Media Gateway Test")
                    docs = await client.get("/docs")
                    self.assertEqual(docs.status_code, 200)
                    self.assertIn("swagger-ui", docs.text)
                    exported = await client.get("/admin/export/toonflow.ts")
                    self.assertEqual(exported.status_code, 200)
                    self.assertIn("mediaGateway", exported.text)
                    self.assertIn("attachment", exported.headers.get("content-disposition", "").lower())

    async def test_cancel_unknown_task_returns_404(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            settings = make_settings(tmp)
            mock = MockComfy()
            app = create_app(settings, comfy_transport=httpx.MockTransport(mock))
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
                    response = await client.post("/v1/videos/vid_missing/cancel")
                    self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()





class ContextIRTransport:
    def __init__(self, content: str = '{"ok":true}') -> None:
        self.content = content
        self.requests: list[dict] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        self.requests.append(payload)
        return httpx.Response(200, json={"choices": [{"message": {"content": self.content}}]}, request=request)


class LLMProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_provider_uses_metadata_response_format(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            settings = make_settings(Path(raw))
            transport = ContextIRTransport()
            original = httpx.AsyncClient
            class Client(httpx.AsyncClient):
                def __init__(self, *args, **kwargs):
                    kwargs["transport"] = httpx.MockTransport(transport)
                    super().__init__(*args, **kwargs)
            httpx.AsyncClient = Client
            try:
                await OpenAICompatibleClient(settings).complete(
                    {"base_url": "http://local/v1", "model": "local", "kind": "local"},
                    [{"role": "user", "content": "x"}],
                    response_format={"type": "json_object"},
                )
            finally:
                httpx.AsyncClient = original
            payload = transport.requests[0]
            self.assertNotIn("response_format", payload)
            self.assertEqual(json.loads(payload["metadata"]["response_format"])["type"], "json_object")
            self.assertEqual(json.loads(payload["metadata"]["chat_template_kwargs"])["enable_thinking"], False)

    async def test_online_provider_keeps_top_level_response_format(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            settings = make_settings(Path(raw))
            transport = ContextIRTransport()
            original = httpx.AsyncClient
            class Client(httpx.AsyncClient):
                def __init__(self, *args, **kwargs):
                    kwargs["transport"] = httpx.MockTransport(transport)
                    super().__init__(*args, **kwargs)
            httpx.AsyncClient = Client
            try:
                await OpenAICompatibleClient(settings).complete(
                    {"base_url": "http://online/v1", "model": "online", "kind": "spark", "api_key": "key"},
                    [{"role": "user", "content": "x"}],
                    response_format={"type": "json_object"},
                )
            finally:
                httpx.AsyncClient = original
            payload = transport.requests[0]
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertNotIn("metadata", payload)

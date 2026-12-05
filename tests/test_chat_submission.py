from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import httpx

from media_gateway.main import create_app
from test_gateway import MockComfy, make_settings


def _seed_image_model(app) -> None:
    graph = {
        "1": {"class_type": "EmptyImage", "inputs": {"width": 64, "height": 64, "prompt": "", "seed": 0}},
        "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "test"}},
    }
    app.state.admin.upsert(
        "video_models",
        {
            "id": "test-image",
            "name": "Test image",
            "enabled": True,
            "context_ir_enabled": False,
            "config_json": {
                "media_type": "image",
                "generation": {
                    "modes": ["text", "reference"],
                    "max_images": 4,
                    "resolutions": ["custom"],
                    "custom_dimensions": {"min": 16, "max": 1024, "step": 16},
                    "defaults": {"mode": "text", "resolution": "custom", "ratio": "1:1"},
                },
            },
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "api_json": graph,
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
        },
    )


class ChatSubmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_acceptance_retries_are_durable_and_cancel_is_scoped(self):
        with tempfile.TemporaryDirectory() as raw:
            settings = replace(make_settings(Path(raw)), worker_count=0)
            mock = MockComfy()
            body = {"model": "minimaxh3", "content": [{"type": "text", "text": "a cat by the window"}], "duration": 1}
            headers = {"Idempotency-Key": "thread-A:reply-A"}
            app = create_app(settings, comfy_transport=httpx.MockTransport(mock))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
                    first, duplicate = await asyncio.gather(*[client.post("/v1/videos/generations", json=body, headers=headers) for _ in range(2)])
                    self.assertEqual(first.status_code, 202, first.text)
                    self.assertEqual(duplicate.status_code, 200, duplicate.text)
                    task_id = first.json()["id"]
                    self.assertEqual(task_id, duplicate.json()["id"])
                    conflict = await client.post("/v1/videos/generations", json={**body, "duration": 2}, headers=headers)
                    self.assertEqual(conflict.status_code, 409)
                    other = await client.post("/v1/videos/generations", json=body, headers={"Idempotency-Key": "thread-B:reply-B"})
                    self.assertNotEqual(task_id, other.json()["id"])
                    await client.post(f"/v1/tasks/{task_id}/cancel")
                    duplicate_cancelled = await client.post("/v1/videos/generations", json=body, headers=headers)
                    self.assertEqual(duplicate_cancelled.json()["id"], task_id)
                    self.assertEqual(duplicate_cancelled.json()["status"], "cancelled")
                    self.assertNotEqual((await client.get(f'/v1/tasks/{other.json()["id"]}')).json()["status"], "cancelled")
                    self.assertEqual(app.state.manager.store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 2)
            restarted = create_app(settings, comfy_transport=httpx.MockTransport(MockComfy()))
            async with restarted.router.lifespan_context(restarted):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=restarted), base_url="http://gateway") as client:
                    recovered = await client.post("/v1/videos/generations", json=body, headers=headers)
                    self.assertEqual(recovered.json()["id"], task_id)
                    self.assertEqual(recovered.json()["status"], "cancelled")
                    self.assertEqual(restarted.state.manager.store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 2)

    async def test_idempotency_replays_across_gateway_origins_for_local_media_urls(self):
        with tempfile.TemporaryDirectory() as raw:
            settings = replace(make_settings(Path(raw)), worker_count=0)
            app = create_app(settings, comfy_transport=httpx.MockTransport(MockComfy()))
            async with app.router.lifespan_context(app):
                _seed_image_model(app)
                tailscale_origin = "http://100.127.169.67:18889"
                local_origin = "http://127.0.0.1:18889"
                media_path = "/admin/chat/sessions/chat_s1/messages/msg_u1/media/inputs/image-01.jpg"
                output_path = "/v1/tasks/tsk_prev123/outputs/output-1"

                async with (
                    httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=tailscale_origin) as remote_client,
                    httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=local_origin) as local_client,
                ):
                    # 1. Image generation with gateway-local chat attachment replayed across two origins -> 200 replay
                    img_key = {"Idempotency-Key": "chat_s1:reply_img_1"}
                    img_body_remote = {
                        "model": "test-image",
                        "prompt": "keep composition",
                        "resolution": "custom",
                        "width": 64,
                        "height": 64,
                        "images": [{"url": tailscale_origin + media_path, "name": "ref.jpg"}],
                    }
                    img_body_local = {
                        **img_body_remote,
                        "images": [{"url": local_origin + media_path, "name": "ref.jpg"}],
                    }
                    created = await remote_client.post("/v1/images/generations", json=img_body_remote, headers=img_key)
                    self.assertEqual(created.status_code, 202, created.text)
                    self.assertEqual(created.headers.get("Idempotency-Replayed"), "false")

                    replayed = await local_client.post("/v1/images/generations", json=img_body_local, headers=img_key)
                    self.assertEqual(replayed.status_code, 200, replayed.text)
                    self.assertEqual(replayed.headers.get("Idempotency-Replayed"), "true")
                    self.assertEqual(replayed.json()["id"], created.json()["id"])

                    # Different local media path with same key MUST still conflict (409)
                    diff_path = await local_client.post(
                        "/v1/images/generations",
                        json={
                            **img_body_remote,
                            "images": [{"url": local_origin + "/admin/chat/sessions/chat_s1/messages/msg_u1/media/inputs/image-02.jpg", "name": "ref.jpg"}],
                        },
                        headers=img_key,
                    )
                    self.assertEqual(diff_path.status_code, 409)

                    # External origin spoofing gateway media path MUST still conflict (409)
                    spoofed_origin = await local_client.post(
                        "/v1/images/generations",
                        json={
                            **img_body_remote,
                            "images": [{"url": "http://external.example" + media_path, "name": "ref.jpg"}],
                        },
                        headers=img_key,
                    )
                    self.assertEqual(spoofed_origin.status_code, 409)

                    # 2. Video generation with gateway-local chat media + task output replayed across origins -> 200 replay
                    vid_key = {"Idempotency-Key": "chat_s1:reply_vid_1"}
                    vid_body_remote = {
                        "model": "minimaxh3",
                        "duration": 1,
                        "content": [
                            {"type": "text", "text": "pan smoothly"},
                            {"type": "image_url", "image_url": {"url": tailscale_origin + media_path, "name": "a.jpg"}, "role": "reference_image"},
                            {"type": "image_url", "image_url": {"url": tailscale_origin + output_path, "name": "b.png"}, "role": "reference_image"},
                        ],
                    }
                    vid_body_local = {
                        **vid_body_remote,
                        "content": [
                            {"type": "text", "text": "pan smoothly"},
                            {"type": "image_url", "image_url": {"url": local_origin + media_path, "name": "a.jpg"}, "role": "reference_image"},
                            {"type": "image_url", "image_url": {"url": local_origin + output_path, "name": "b.png"}, "role": "reference_image"},
                        ],
                    }
                    v_created = await remote_client.post("/v1/videos/generations", json=vid_body_remote, headers=vid_key)
                    self.assertEqual(v_created.status_code, 202, v_created.text)
                    v_replayed = await local_client.post("/v1/videos/generations", json=vid_body_local, headers=vid_key)
                    self.assertEqual(v_replayed.status_code, 200, v_replayed.text)
                    self.assertEqual(v_replayed.json()["id"], v_created.json()["id"])

                    # 3. Distinct external URLs with same key MUST still conflict (409)
                    ext_key = {"Idempotency-Key": "chat_s1:reply_ext_1"}
                    ext_a = await remote_client.post(
                        "/v1/images/generations",
                        json={**img_body_remote, "images": [{"url": "https://cdn-a.example/photo.png", "name": "p.png"}]},
                        headers=ext_key,
                    )
                    self.assertEqual(ext_a.status_code, 202, ext_a.text)
                    ext_b = await local_client.post(
                        "/v1/images/generations",
                        json={**img_body_remote, "images": [{"url": "https://cdn-b.example/photo.png", "name": "p.png"}]},
                        headers=ext_key,
                    )
                    self.assertEqual(ext_b.status_code, 409)

    async def test_legacy_unversioned_fingerprint_replays_across_origins(self):
        with tempfile.TemporaryDirectory() as raw:
            settings = replace(make_settings(Path(raw)), worker_count=0)
            app = create_app(settings, comfy_transport=httpx.MockTransport(MockComfy()))
            async with app.router.lifespan_context(app):
                _seed_image_model(app)
                tailscale_origin = "http://100.127.169.67:18889"
                local_origin = "http://127.0.0.1:18889"
                media_path = "/admin/chat/sessions/chat_old/messages/msg_old/media/inputs/image-01.jpg"
                key = "chat_old:reply_old"
                req_remote = {
                    "model": "test-image",
                    "prompt": "legacy task",
                    "resolution": "custom",
                    "width": 64,
                    "height": 64,
                    "images": [{"url": tailscale_origin + media_path, "name": "old.jpg"}],
                }
                req_local = {
                    **req_remote,
                    "images": [{"url": local_origin + media_path, "name": "old.jpg"}],
                }
                async with (
                    httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=tailscale_origin) as remote_client,
                    httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=local_origin) as local_client,
                ):
                    created = await remote_client.post("/v1/images/generations", json=req_remote, headers={"Idempotency-Key": key})
                    self.assertEqual(created.status_code, 202, created.text)
                    task_id = created.json()["id"]

                    # Downgrade the stored task row to simulate a pre-upgrade v1 raw fingerprint.
                    store = app.state.manager.store
                    row = store.get(task_id)
                    req_obj = dict(row["request"])
                    req_obj.pop("client_request_fingerprint_version", None)
                    req_obj["client_request_fingerprint"] = hashlib.sha256(
                        json.dumps(req_obj["original_request"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
                    ).hexdigest()
                    store.connection.execute(
                        "UPDATE tasks SET request_json = ? WHERE id = ?",
                        (json.dumps(req_obj, ensure_ascii=False), task_id),
                    )
                    store.connection.commit()

                    same_origin = await remote_client.post("/v1/images/generations", json=req_remote, headers={"Idempotency-Key": key})
                    self.assertEqual(same_origin.status_code, 200, same_origin.text)
                    cross_origin = await local_client.post("/v1/images/generations", json=req_local, headers={"Idempotency-Key": key})
                    self.assertEqual(cross_origin.status_code, 200, cross_origin.text)
                    changed = await local_client.post("/v1/images/generations", json={**req_local, "prompt": "different"}, headers={"Idempotency-Key": key})
                    self.assertEqual(changed.status_code, 409)



import asyncio
import base64
import json

import httpx
import pytest

from comfyui2api.clients.tela import UNKNOWN, TelaClient
from comfyui2api.core.exceptions import TelaError
from tests.support.factories import PNG_BYTES

BACKEND = {"base_url": "https://gpu/tela", "auth_mode": "bearer", "comfyui_token": "test-key"}
VIDEO = {
    "media_type": "video", "tela_options": {"audio": "none", "steps": 4}, "seconds": 2,
    "seed": 12, "width": 608, "height": 352, "upstream_model": "text.safetensors", "prompt": "a lake",
}


def test_should_use_bearer_and_exact_model_when_rendering_json(tmp_path):
    def handle(req):
        assert req.url.path == "/tela/v1/videos"
        assert req.headers["Authorization"] == "Bearer test-key"
        assert req.headers["X-Request-Id"] == "trace"
        assert json.loads(req.content) == {
            "model": "text.safetensors", "size": "608x352", "prompt": "a lake", "seed": 12,
            "seconds": 2, "audio": "none", "steps": 4,
        }
        return httpx.Response(200, json={"id": "remote-123"})

    async def run():
        async with TelaClient(BACKEND, httpx.MockTransport(handle)) as client:
            assert await client.submit(VIDEO, tmp_path, "trace") == "remote-123"

    asyncio.run(run())


def test_should_preserve_multipart_order_when_mixing_references(tmp_path):
    def asset(kind):
        path = tmp_path / kind
        path.write_bytes(kind.encode())
        return {"path": kind, "mime_type": kind + "/test"}

    def handle(req):
        assert "multipart/form-data" in req.headers["content-type"]
        assert req.content.index(b'name="video"') < req.content.index(b'name="image"') < req.content.index(b'name="audio"')
        assert b"audio=none" in req.content
        return httpx.Response(200, json={"id": "ref-123"})

    async def run():
        data = dict(VIDEO, images=[asset("image")], videos=[asset("video")], audios=[asset("audio")])
        data["referenceOrder"] = [{"type": k, "index": 1} for k in ("video", "image", "audio")]
        async with TelaClient(BACKEND, httpx.MockTransport(handle)) as client:
            assert await client.submit(data, tmp_path, "trace") == "ref-123"

    asyncio.run(run())


def test_should_upload_the_local_file_when_editing_an_image(tmp_path):
    def handle(req):
        assert req.url.path == "/tela/v1/images/edits"
        assert b'name="image"' in req.content and PNG_BYTES in req.content
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode()}]})

    async def run():
        (tmp_path / "ref.png").write_bytes(PNG_BYTES)
        data = dict(VIDEO, media_type="image", images=[{"path": "ref.png", "mime_type": "image/png"}],
                    output_format="png", tela_options={})
        async with TelaClient(BACKEND, httpx.MockTransport(handle)) as client:
            assert await client.image(data, tmp_path, 0, "trace", 5) == PNG_BYTES

    asyncio.run(run())


@pytest.mark.parametrize(("status", "code"), [(401, "TELA_AUTH"), (413, "TELA_TOO_LARGE"), (503, UNKNOWN), (200, UNKNOWN)])
def test_should_sanitize_submission_errors_when_upstream_returns_invalid_responses(tmp_path, status, code):
    def handle(req):
        return httpx.Response(status, json={"id": "../other", "detail": "test-key"})

    async def run():
        async with TelaClient(BACKEND, httpx.MockTransport(handle)) as client:
            with pytest.raises(TelaError) as exc:
                await client.submit(VIDEO, tmp_path, "trace")
            assert exc.value.code == code and "test-key" not in str(exc.value)

    asyncio.run(run())


def test_should_discard_temp_file_when_video_body_is_invalid(tmp_path):
    async def run():
        handler = httpx.MockTransport(lambda req: httpx.Response(200, content=b"error"))
        async with TelaClient(BACKEND, handler) as client:
            with pytest.raises(TelaError, match="MP4"):
                await client.download("id", tmp_path / "output.mp4")
        assert not list(tmp_path.iterdir())

    asyncio.run(run())

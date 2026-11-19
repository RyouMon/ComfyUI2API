from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from media_gateway.main import create_app
from test_gateway import make_settings


class LLMTransport:
    def __init__(self, response: httpx.Response | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.response = response or httpx.Response(
            200,
            json={"choices": [{"message": {"content": "OK"}}]},
        )

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(
            self.response.status_code,
            content=self.response.content,
            headers=self.response.headers,
            request=request,
        )


@pytest.mark.anyio
async def test_llm_provider_connection_test_uses_saved_key_without_persisting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    llm = LLMTransport()
    client_class = httpx.AsyncClient

    class Client(client_class):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(llm)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    # Windows checkouts may normalize the bundled LF skill files to CRLF before
    # the existing integrity test runs; this endpoint test does not exercise that
    # unrelated asset verification path.
    monkeypatch.setattr("media_gateway.admin_store.read_official", lambda path: "official skill")
    monkeypatch.setattr("media_gateway.official_skills.read_official", lambda path: "official skill")
    settings = make_settings(tmp_path)
    app = create_app(settings, comfy_transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))

    async with app.router.lifespan_context(app):
        app.state.admin.upsert(
            "llm_providers",
            {
                "name": "测试提供商",
                "kind": "openai_compatible",
                "base_url": "http://llm.test/v1",
                "chat_path": "/chat/completions",
                "model": "test-model",
                "api_key": "saved-key",
                "enabled": True,
            },
            "test-provider",
        )
        async with client_class(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
            response = await client.post(
                "/admin/llm-providers/test",
                json={
                    "id": "test-provider",
                    "base_url": "http://llm.test/v1",
                    "model": "test-model",
                    "api_key": "",
                },
            )

        assert response.status_code == 200
        assert response.json()["ok"] is True
        assert response.json()["model"] == "test-model"
        assert len(llm.requests) == 1
        assert llm.requests[0].url == "http://llm.test/v1/chat/completions"
        assert llm.requests[0].headers["authorization"] == "Bearer saved-key"
        assert json.loads(llm.requests[0].content)["messages"] == [{"role": "user", "content": "请仅回复 OK。"}]
        assert app.state.admin.get_with_secrets("llm_providers", "test-provider")["api_key"] == "saved-key"


@pytest.mark.anyio
async def test_llm_provider_connection_test_maps_upstream_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    llm = LLMTransport(httpx.Response(401, text="invalid key"))
    client_class = httpx.AsyncClient

    class Client(client_class):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(llm)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr("media_gateway.admin_store.read_official", lambda path: "official skill")
    monkeypatch.setattr("media_gateway.official_skills.read_official", lambda path: "official skill")
    settings = make_settings(tmp_path)
    app = create_app(settings, comfy_transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))

    async with app.router.lifespan_context(app):
        async with client_class(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
            response = await client.post(
                "/admin/llm-providers/test",
                json={"base_url": "http://llm.test/v1", "model": "test-model", "api_key": "bad-key"},
            )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "LLM_HTTP"

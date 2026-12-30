from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import httpx

from comfyui2api.clients.llm import OpenAICompatibleClient
from tests.support.fakes.llm import ContextIRTransport
from tests.support.settings import make_settings


class LLMProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_should_send_response_format_in_metadata_when_provider_is_local(
        self,
    ) -> None:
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
            self.assertEqual(
                json.loads(payload["metadata"]["response_format"])["type"],
                "json_object",
            )
            self.assertEqual(
                json.loads(payload["metadata"]["chat_template_kwargs"])[
                    "enable_thinking"
                ],
                False,
            )

    async def test_should_send_top_level_response_format_when_provider_is_online(
        self,
    ) -> None:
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
                    {
                        "base_url": "http://online/v1",
                        "model": "online",
                        "kind": "spark",
                        "api_key": "key",
                    },
                    [{"role": "user", "content": "x"}],
                    response_format={"type": "json_object"},
                )
            finally:
                httpx.AsyncClient = original
            payload = transport.requests[0]
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertNotIn("metadata", payload)


from types import SimpleNamespace

import pytest

from comfyui2api.clients.llm import LLMError


def test_should_use_configured_proxy_when_creating_client():
    options = OpenAICompatibleClient._client_options(
        {
            "config_json": {
                "proxy_url": "http://host.docker.internal:7890",
                "tls_verify": False,
            },
        }
    )
    assert options == {"proxy": "http://host.docker.internal:7890", "verify": False}


def test_should_reject_proxy_when_credentials_are_embedded():
    with pytest.raises(LLMError) as error:
        OpenAICompatibleClient._client_options(
            {"config_json": {"proxy_url": "http://user:pass@proxy:7890"}}
        )
    assert error.value.code == "LLM_CONFIG_INVALID"


@pytest.mark.anyio
async def test_should_retain_only_usage_when_requesting_deepseek_final_output(
    monkeypatch,
):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": '{"prompt":"a fox"}',
                            "reasoning_content": "private reasoning",
                        },
                    }
                ],
                "usage": {"completion_tokens": 8},
            },
        )

    client_class = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw),
    )
    client = OpenAICompatibleClient(SimpleNamespace(comfyui_timeout_seconds=10))
    result = await client.complete(
        {
            "base_url": "http://provider/v1",
            "model": "deepseek-flash",
            "api_key": "test",
        },
        [{"role": "user", "content": "caption"}],
    )
    assert seen[0]["thinking"] == {"type": "disabled"}
    assert result == '{"prompt":"a fox"}'
    assert client.last_response_metadata["usage"]["completion_tokens"] == 8
    assert "private reasoning" not in json.dumps(client.last_response_metadata)


@pytest.mark.anyio
async def test_should_reject_incomplete_prompt_when_reply_is_truncated(monkeypatch):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {
                            "content": "",
                            "reasoning_content": "private reasoning",
                        },
                    }
                ],
                "usage": {"completion_tokens": 4096},
            },
        )

    client_class = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw),
    )
    client = OpenAICompatibleClient(SimpleNamespace(comfyui_timeout_seconds=10))
    with pytest.raises(LLMError) as error:
        await client.complete(
            {
                "base_url": "http://provider/v1",
                "model": "deepseek-flash",
                "api_key": "test",
            },
            [{"role": "user", "content": "caption"}],
        )
    assert error.value.code == "LLM_OUTPUT_LIMIT"
    assert client.last_response_metadata["finish_reason"] == "length"


@pytest.mark.anyio
async def test_should_honor_model_limits_when_provider_has_per_model_settings(
    monkeypatch,
):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": "OK"}}]},
        )

    client_class = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw),
    )
    client = OpenAICompatibleClient(SimpleNamespace(comfyui_timeout_seconds=10))
    provider = {
        "base_url": "http://provider/v1",
        "model": "deepseek-chat",
        "api_key": "test",
        "models": [
            {
                "model": "deepseek-chat",
                "name": "DeepSeek Chat",
                "max_tokens": 8192,
                "context_length": 32768,
            }
        ],
    }

    assert (
        await client.complete(provider, [{"role": "user", "content": "caption"}])
        == "OK"
    )
    assert seen[0]["max_tokens"] == 8192
    assert client.last_response_metadata["max_tokens"] == 8192
    assert client.last_response_metadata["context_length"] == 32768

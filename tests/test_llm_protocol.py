import json
from types import SimpleNamespace
import httpx
import pytest
from media_gateway.llm import OpenAICompatibleClient, LLMError

@pytest.fixture
def anyio_backend():
    return 'asyncio'


def test_provider_proxy_options_are_read_from_control_plane_config():
    options = OpenAICompatibleClient._client_options({
        "config_json": {"proxy_url": "http://host.docker.internal:7890", "tls_verify": False},
    })
    assert options == {"proxy": "http://host.docker.internal:7890", "verify": False}


def test_provider_proxy_rejects_embedded_credentials():
    with pytest.raises(LLMError) as error:
        OpenAICompatibleClient._client_options({"config_json": {"proxy_url": "http://user:pass@proxy:7890"}})
    assert error.value.code == "LLM_CONFIG_INVALID"

@pytest.mark.anyio
async def test_deepseek_caption_uses_final_output_mode_and_keeps_only_usage(monkeypatch):
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':'{"prompt":"a fox"}', 'reasoning_content':'private reasoning'}}], 'usage':{'completion_tokens':8}})
    client_class = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw))
    client = OpenAICompatibleClient(SimpleNamespace(comfyui_timeout_seconds=10))
    result = await client.complete({'base_url':'http://provider/v1','model':'deepseek-flash','api_key':'test'}, [{'role':'user','content':'caption'}])
    assert seen[0]['thinking'] == {'type':'disabled'}
    assert result == '{"prompt":"a fox"}'
    assert client.last_response_metadata['usage']['completion_tokens'] == 8
    assert 'private reasoning' not in json.dumps(client.last_response_metadata)

@pytest.mark.anyio
async def test_truncated_reply_is_not_treated_as_a_complete_prompt(monkeypatch):
    def handler(request):
        return httpx.Response(200, json={'choices':[{'finish_reason':'length','message':{'content':'', 'reasoning_content':'private reasoning'}}], 'usage':{'completion_tokens':4096}})
    client_class = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw))
    client = OpenAICompatibleClient(SimpleNamespace(comfyui_timeout_seconds=10))
    with pytest.raises(LLMError) as error:
        await client.complete({'base_url':'http://provider/v1','model':'deepseek-flash','api_key':'test'}, [{'role':'user','content':'caption'}])
    assert error.value.code == 'LLM_OUTPUT_LIMIT'
    assert client.last_response_metadata['finish_reason'] == 'length'


@pytest.mark.anyio
async def test_model_level_output_and_context_limits_are_applied(monkeypatch):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': 'OK'}}]})

    client_class = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw))
    client = OpenAICompatibleClient(SimpleNamespace(comfyui_timeout_seconds=10))
    provider = {
        'base_url': 'http://provider/v1',
        'model': 'deepseek-chat',
        'api_key': 'test',
        'models': [{'model': 'deepseek-chat', 'name': 'DeepSeek Chat', 'max_tokens': 8192, 'context_length': 32768}],
    }

    assert await client.complete(provider, [{'role': 'user', 'content': 'caption'}]) == 'OK'
    assert seen[0]['max_tokens'] == 8192
    assert client.last_response_metadata['max_tokens'] == 8192
    assert client.last_response_metadata['context_length'] == 32768

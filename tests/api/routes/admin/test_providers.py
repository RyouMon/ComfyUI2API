from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from comfyui2api.main import create_app
from tests.support.settings import make_settings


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
async def test_should_reuse_key_without_saving_when_checking_provider_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    monkeypatch.setattr(
        "comfyui2api.services.admin.read_official", lambda path: "official skill"
    )
    monkeypatch.setattr(
        "comfyui2api.prompting.skills.official.read_official",
        lambda path: "official skill",
    )
    settings = make_settings(tmp_path)
    app = create_app(
        settings,
        comfy_transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={})
        ),
    )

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
        async with client_class(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway"
        ) as client:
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
        assert json.loads(llm.requests[0].content)["messages"] == [
            {"role": "user", "content": "请仅回复 OK。"}
        ]
        assert (
            app.state.admin.get_with_secrets("llm_providers", "test-provider")[
                "api_key"
            ]
            == "saved-key"
        )


@pytest.mark.anyio
async def test_should_translate_failure_when_provider_is_unreachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = LLMTransport(httpx.Response(401, text="invalid key"))
    client_class = httpx.AsyncClient

    class Client(client_class):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(llm)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(
        "comfyui2api.services.admin.read_official", lambda path: "official skill"
    )
    monkeypatch.setattr(
        "comfyui2api.prompting.skills.official.read_official",
        lambda path: "official skill",
    )
    settings = make_settings(tmp_path)
    app = create_app(
        settings,
        comfy_transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={})
        ),
    )

    async with app.router.lifespan_context(app):
        async with client_class(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway"
        ) as client:
            response = await client.post(
                "/admin/llm-providers/test",
                json={
                    "base_url": "http://llm.test/v1",
                    "model": "test-model",
                    "api_key": "bad-key",
                },
            )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "LLM_HTTP"


@pytest.mark.anyio
async def test_should_update_references_when_renaming_and_deleting_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "comfyui2api.services.admin.read_official", lambda path: "official skill"
    )
    monkeypatch.setattr(
        "comfyui2api.prompting.skills.official.read_official",
        lambda path: "official skill",
    )
    settings = make_settings(tmp_path)
    app = create_app(
        settings,
        comfy_transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={})
        ),
    )

    async with app.router.lifespan_context(app):
        admin = app.state.admin
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway"
        ) as client:
            # Create provider via POST.
            created = await client.post(
                "/admin/llm-providers",
                json={
                    "id": "huihui-27b-q4",
                    "name": "huihui-27b-q4",
                    "kind": "local",
                    "base_url": "http://100.69.95.109:14000/v1",
                    "chat_path": "/chat/completions",
                    "api_key": "secret-token-123",
                    "models": [{"model": "huihui-27b-q4", "name": "huihui-27b-q4"}],
                    "enabled": True,
                },
            )
            assert created.status_code == 200
            assert created.json()["id"] == "huihui-27b-q4"

            # Duplicate ID via POST must return 409 instead of silently overwriting.
            dup = await client.post(
                "/admin/llm-providers",
                json={
                    "id": "huihui-27b-q4",
                    "name": "overwrite-attempt",
                    "base_url": "http://other/v1",
                    "model": "other",
                },
            )
            assert dup.status_code == 409

            # PATCH on nonexistent provider must return 404 instead of silently creating a clone.
            missing = await client.patch(
                "/admin/llm-providers/nonexistent-provider",
                json={"name": "ghost", "base_url": "http://other/v1", "model": "m"},
            )
            assert missing.status_code == 404

            # Attach provider to a generation model (both IR list and media_understanding).
            model_row = admin.list_video_models()[0]
            admin.connection.execute(
                "UPDATE video_models SET ir_provider_id = ?, ir_provider_ids_json = ?, config_json = ? WHERE id = ?",
                (
                    "huihui-27b-q4",
                    '["huihui-27b-q4","local-huihui-qwen38-q6"]',
                    '{"guide_id":"minimax-h3","media_understanding":{"vision_provider_id":"huihui-27b-q4"}}',
                    model_row["id"],
                ),
            )
            admin.connection.commit()

            # Rename via PATCH targeting old ID; omit api_key to preserve secret.
            renamed = await client.patch(
                "/admin/llm-providers/huihui-27b-q4",
                json={
                    "id": "mbp-m5max-localai",
                    "name": "MacBook Pro M5 Max LocalAI",
                    "kind": "local",
                    "base_url": "http://100.69.95.109:14000/v1",
                    "models": [
                        {
                            "model": "qwen4-35b-a3b",
                            "name": "qwen4-35b-a3b",
                            "max_tokens": 10000,
                        }
                    ],
                    "enabled": True,
                },
            )
            assert renamed.status_code == 200
            assert renamed.json()["id"] == "mbp-m5max-localai"
            assert renamed.json()["api_key_configured"] is True

            # Old ID must not remain behind as a stale duplicate, and secret must be preserved.
            assert admin.get("llm_providers", "huihui-27b-q4") is None
            stored = admin.get_with_secrets("llm_providers", "mbp-m5max-localai")
            assert stored is not None
            assert stored["api_key"] == "secret-token-123"
            assert [m["model"] for m in stored["models"]] == ["qwen4-35b-a3b"]

            # References on video_models must have followed the rename.
            refreshed_model = admin.get("video_models", model_row["id"])
            assert refreshed_model["ir_provider_id"] == "mbp-m5max-localai"
            assert refreshed_model["ir_provider_ids"] == [
                "mbp-m5max-localai",
                "local-huihui-qwen38-q6",
            ]
            assert (
                refreshed_model["config_json"]["media_understanding"][
                    "vision_provider_id"
                ]
                == "mbp-m5max-localai"
            )

            # Renaming onto an already existing ID must return 409.
            collide = await client.patch(
                "/admin/llm-providers/mbp-m5max-localai",
                json={
                    "id": "local-huihui-qwen38-q6",
                    "models": [{"model": "qwen4-35b-a3b", "name": "qwen4-35b-a3b"}],
                },
            )
            assert collide.status_code == 409

            # Deleting a provider cleans up video_models references and survives restart.
            deleted = await client.delete("/admin/llm-providers/mbp-m5max-localai")
            assert deleted.status_code == 200
            assert deleted.json()["deleted"] is True
            after_delete_model = admin.get("video_models", model_row["id"])
            assert after_delete_model["ir_provider_id"] == "local-huihui-qwen38-q6"
            assert after_delete_model["ir_provider_ids"] == ["local-huihui-qwen38-q6"]
            assert (
                "vision_provider_id"
                not in after_delete_model["config_json"]["media_understanding"]
            )

            admin.seed_defaults(settings)
            assert admin.get("llm_providers", "mbp-m5max-localai") is None
            assert admin.get("llm_providers", "local-huihui-qwen38-vision") is None


from unittest.mock import AsyncMock

from comfyui2api.clients.llm import OpenAICompatibleClient
from tests.support.provider_config import TABLE, URL, provider


@pytest.mark.parametrize(
    ("method", "path", "code"),
    [
        ("POST", URL, "CONFIG_INVALID"),
        ("PATCH", f"{URL}/studio", "CONFIG_INVALID"),
        ("PUT", f"{URL}/studio", "CONFIG_INVALID"),
        ("POST", f"{URL}/test", "LLM_CONFIG_INVALID"),
    ],
)
def test_should_reject_before_writing_or_sending_when_configuration_is_malformed(
    service,
    monkeypatch,
    method,
    path,
    code,
):
    client, _, app = service
    admin = app.state.admin
    probe = AsyncMock()
    monkeypatch.setattr(OpenAICompatibleClient, "complete", probe)
    invalid = {
        **provider(),
        "model": "text",
        "config_json": '{"proxy_url":"do-not-echo"',
    }
    if path != URL:
        assert client.post(URL, json=provider()).status_code == 200
    before = admin.get_raw(TABLE, "studio")
    response = client.request(method, path, json=invalid)
    assert response.status_code == 422 and response.json()["detail"]["code"] == code
    probe.assert_not_awaited()
    assert "do-not-echo" not in response.text and "fixture-key" not in response.text
    assert admin.get_raw(TABLE, "studio") == before


@pytest.mark.parametrize("echo_model", [{}, {"model": "text"}])
def test_should_preserve_models_and_key_when_updating_encoded_configuration(
    service, echo_model
):
    client, _, app = service
    payload = provider()
    payload["config_json"] = json.dumps(payload["config_json"])
    created = client.post(URL, json=payload)
    assert created.status_code == 200
    models = created.json()["models"]
    assert [item["model"] for item in models] == ["text", "vision"]
    changed = client.patch(f"{URL}/studio", json={"name": "Edited"})
    assert changed.status_code == 200
    assert changed.json()["config_json"] == created.json()["config_json"]
    updated = client.patch(
        f"{URL}/studio", json={**echo_model, "config_json": {"tls_verify": True}}
    )
    assert updated.status_code == 200
    assert updated.json()["config_json"] == {"tls_verify": True, "models": models}
    assert updated.json()["models"] == models
    assert updated.json()["api_key_configured"] and "fixture-key" not in updated.text
    assert app.state.admin.get_with_secrets(TABLE, "studio")["api_key"] == "fixture-key"


@pytest.mark.parametrize(
    ("method", "path", "content"),
    [
        ("POST", URL, b'{"id":"studio","config_json":'),
        ("PATCH", f"{URL}/studio", b"null"),
        ("POST", f"{URL}/test", b'{"id":"studio",'),
    ],
)
def test_should_return_client_error_when_request_is_truncated_or_not_object(
    service, method, path, content
):
    client, _, app = service
    store = app.state.admin
    store.upsert(TABLE, provider())
    before = store.get_raw(TABLE, "studio")
    response = client.request(
        method, path, content=content, headers={"Content-Type": "application/json"}
    )
    assert (
        response.status_code == 422
        and response.json()["detail"]["code"] == "CONFIG_INVALID"
    )
    assert store.get_raw(TABLE, "studio") == before


def test_should_reject_connection_test_when_saved_configuration_is_corrupt(
    service, monkeypatch
):
    client, _, app = service
    store = app.state.admin
    store.upsert(TABLE, provider())
    with store.connection:
        store.connection.execute(
            "UPDATE llm_providers SET config_json='broken' WHERE id='studio'"
        )
    probe = AsyncMock()
    monkeypatch.setattr(OpenAICompatibleClient, "complete", probe)
    result = client.post(f"{URL}/test", json={"id": "studio"})
    assert (
        result.status_code == 422
        and result.json()["detail"]["code"] == "LLM_CONFIG_INVALID"
    )
    probe.assert_not_awaited()


def test_should_validate_submitted_directory_when_testing_saved_provider(
    service, monkeypatch
):
    client, _, app = service
    store = app.state.admin
    store.upsert(TABLE, provider())
    before = store.get_raw(TABLE, "studio")
    probe = AsyncMock()
    monkeypatch.setattr(OpenAICompatibleClient, "complete", probe)
    rejected = client.post(f"{URL}/test", json={"id": "studio", "models": "[bad"})
    assert rejected.status_code == 422
    probe.assert_not_awaited()
    ok = client.post(f"{URL}/test", json={"id": "studio", "models": ["draft"]})
    assert ok.status_code == 200 and ok.json()["model"] == "draft"
    assert probe.await_args.args[0]["model"] == "draft"
    assert store.get_raw(TABLE, "studio") == before

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from comfyui2api.preview import examples as ex
from comfyui2api.preview.main import app
from tests.support.settings import ROOT


def test_should_match_exported_document_when_loading_preview_schema():
    exported = ROOT / "docs/api-design/openapi.json"
    assert app.openapi() == json.loads(exported.read_text(encoding="utf-8"))


def test_should_omit_streaming_routes_when_exporting_the_draft():
    schema = app.openapi()
    methods = {
        (path, method) for path, item in schema["paths"].items() for method in item
    }
    assert len(methods) == 11
    assert ("/v1/images/generations", "post") in methods
    assert ("/v1/videos/generations", "post") in methods
    assert not any("/events" in path or "/v1/videos/{" in path for path, _ in methods)
    assert "text/event-stream" not in json.dumps(schema)
    for name in ["ImageGenerationRequest", "VideoGenerationRequest"]:
        properties = schema["components"]["schemas"][name]["properties"]
        assert not {"stream", "watermark", "response_format", "other"} & set(properties)
        assert schema["components"]["schemas"][name]["additionalProperties"] is False
    assert schema["x-preview-only"] is True
    assert set(schema["components"]["securitySchemes"]) == {"GatewayBearer"}


def test_should_return_501_when_valid_requests_reach_preview():
    client = TestClient(app)
    for path, data in [
        ("/v1/images/generations", ex.IMAGE_EXAMPLES["text"]["value"]),
        ("/v1/videos/generations", ex.VIDEO_EXAMPLES["text"]["value"]),
    ]:
        response = client.post(
            path, json=data, headers={"Idempotency-Key": "preview-only"}
        )
        assert response.status_code == 501
        assert response.json()["error"]["code"] == "CONTRACT_PREVIEW_ONLY"
    for method, path in [
        ("get", "/v1/tasks"),
        ("get", "/v1/tasks/tsk_demo"),
        ("get", "/v1/tasks/tsk_demo/details"),
        ("post", "/v1/tasks/tsk_demo/cancel"),
        ("delete", "/v1/tasks/tsk_demo"),
        ("get", "/v1/tasks/tsk_demo/inputs/in_1"),
        ("get", "/v1/tasks/tsk_demo/outputs/out_1"),
        ("get", "/v1/models"),
        ("get", "/v1/models/minimaxh3"),
    ]:
        assert getattr(client, method)(path).status_code == 501


def test_should_redact_media_when_validation_fails():
    client = TestClient(app)
    payload = {**ex.IMAGE_EXAMPLES["text"]["value"], "watermark": False}
    response = client.post(
        "/v1/images/generations", json=payload, headers={"Idempotency-Key": "test"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert all("input" not in entry for entry in response.json()["error"]["details"])
    assert response.headers["X-Request-ID"] == response.json()["request_id"]
    assert (
        client.post(
            "/v1/images/generations", json=ex.IMAGE_EXAMPLES["text"]["value"]
        ).status_code
        == 422
    )


def test_should_serve_identical_schema_when_download_is_requested():
    client = TestClient(app)
    schema = client.get("/openapi.json")
    download = client.get("/openapi.json?download=true")
    assert schema.status_code == download.status_code == 200
    assert schema.json() == download.json() == app.openapi()
    assert "attachment" in download.headers["content-disposition"]
    assert "/assets/swagger-ui-bundle.js" in client.get("/docs").text

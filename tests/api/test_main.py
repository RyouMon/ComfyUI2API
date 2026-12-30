from __future__ import annotations

import json

from tests.support.factories import body
from tests.support.settings import ROOT


def test_should_preserve_public_schema_when_serving_openapi(gateway):
    client, _ = gateway
    expected = json.loads(
        (ROOT / "tests/fixtures/production.openapi.json").read_text(encoding="utf-8")
    )
    actual = client.get("/openapi.json").json()
    # The service name is configurable. Preserve all other contract fields.
    actual["info"]["title"] = expected["info"]["title"]
    assert actual == expected


def test_should_exclude_legacy_routes_when_publishing_openapi(gateway):
    client, _ = gateway
    paths = client.get("/openapi.json").json()["paths"]
    tasks = "/v1/tasks/{task_id}"
    expected = {
        "/v1/images/generations": {"post"},
        "/v1/videos/generations": {"post"},
        "/v1/models": {"get"},
        "/v1/models/{model_id}": {"get"},
        "/v1/tasks": {"get"},
        tasks: {"get", "delete"},
        tasks + "/cancel": {"post"},
        tasks + "/retry": {"post"},
        tasks + "/details": {"get"},
        tasks + "/inputs/{input_id}": {"get"},
        tasks + "/outputs/{output_id}": {"get"},
    }
    assert {p: set(ops) for p, ops in paths.items() if p.startswith("/v1/")} == expected
    assert client.post("/v1/videos", json={}).status_code == 404
    for prefix in ("/v1/videos/", "/v1/tasks/"):
        assert client.get(prefix + "missing/events").status_code == 404


def test_should_reject_undeclared_parameters_when_validating_requests(service):
    client, _, _ = service
    paths = client.get("/openapi.json").json()["paths"]
    assert "/v1/images/generations" in paths and "/v1/videos/generations" in paths
    assert "delete" in paths["/v1/tasks/{task_id}"]
    assert "/v1/videos" not in paths
    assert client.post("/v1/images/generations", json=body()).status_code == 422
    assert (
        client.post(
            "/v1/images/generations",
            json=body(parameters={"unbound": 1}),
            headers={"Idempotency-Key": "invalid"},
        ).status_code
        == 422
    )
    assert client.get("/v1/models").status_code == 200

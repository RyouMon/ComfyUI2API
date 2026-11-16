from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
from pwdlib import PasswordHash

from media_gateway.main import create_app
from test_gateway import make_settings


def test_single_password_protects_ui_and_api_with_long_lived_key(tmp_path: Path) -> None:
    settings = replace(
        make_settings(tmp_path),
        auth_password="correct horse",
        auth_secret="test-secret",
        auth_api_key="long-lived-api-key",
        worker_count=0,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/admin/bootstrap").status_code == 401
        assert client.get("/v1/models").status_code == 401

        assert client.post("/auth/login", json={"password": "wrong"}).status_code == 401
        logged_in = client.post("/auth/login", json={"password": "correct horse"})
        assert logged_in.status_code == 200
        assert client.get("/auth/session").json() == {"authenticated": True, "required": True}
        assert client.get("/admin/bootstrap").status_code == 200

        key_response = client.post("/auth/api-key", json={"password": "correct horse"})
        assert key_response.status_code == 200
        assert key_response.json()["api_key"] == "long-lived-api-key"
        assert key_response.json()["key_type"] == "long_lived"
        assert client.get("/v1/models", headers={"Authorization": "Bearer long-lived-api-key"}).status_code == 200
        assert client.get("/v1/models", headers={"X-API-Key": "long-lived-api-key"}).status_code == 200

        form_key = client.post("/auth/token", data={"password": "correct horse"})
        assert form_key.status_code == 200

        client.post("/auth/logout")
        assert client.get("/auth/session").status_code == 401
        assert client.get("/admin/bootstrap", headers={"Authorization": "Bearer long-lived-api-key"}).status_code == 200


def test_gateway_token_remains_a_static_api_credential(tmp_path: Path) -> None:
    settings = replace(make_settings(tmp_path), gateway_token="long-lived-api-token", worker_count=0)
    app = create_app(settings)

    with TestClient(app) as client:
        assert client.get("/v1/models").status_code == 401
        assert client.get("/v1/models", headers={"Authorization": "Bearer long-lived-api-token"}).status_code == 200
        assert client.get("/admin/bootstrap", headers={"x-gateway-token": "long-lived-api-token"}).status_code == 200


def test_argon2_password_hash_is_accepted(tmp_path: Path) -> None:
    password_hash = PasswordHash.recommended().hash("hashed-password")
    settings = replace(make_settings(tmp_path), auth_password_hash=password_hash, auth_secret="test-secret", worker_count=0)
    app = create_app(settings)

    with TestClient(app) as client:
        assert client.post("/auth/login", json={"password": "wrong"}).status_code == 401
        assert client.post("/auth/login", json={"password": "hashed-password"}).status_code == 200

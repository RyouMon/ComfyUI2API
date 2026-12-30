from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
from pwdlib import PasswordHash

from comfyui2api.main import create_app
from tests.support.settings import make_settings


def test_should_protect_ui_and_api_when_password_and_long_lived_key_are_configured(
    tmp_path: Path,
) -> None:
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
        assert client.get("/auth/session").json() == {
            "authenticated": True,
            "required": True,
        }
        assert client.get("/admin/bootstrap").status_code == 200

        key_response = client.post("/auth/api-key", json={"password": "correct horse"})
        assert key_response.status_code == 200
        assert key_response.json()["api_key"] == "long-lived-api-key"
        assert key_response.json()["key_type"] == "long_lived"
        assert (
            client.get(
                "/v1/models", headers={"Authorization": "Bearer long-lived-api-key"}
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/v1/models", headers={"X-API-Key": "long-lived-api-key"}
            ).status_code
            == 200
        )

        form_key = client.post("/auth/token", data={"password": "correct horse"})
        assert form_key.status_code == 200

        client.post("/auth/logout")
        assert client.get("/auth/session").status_code == 401
        assert (
            client.get(
                "/admin/bootstrap",
                headers={"Authorization": "Bearer long-lived-api-key"},
            ).status_code
            == 200
        )


def test_should_accept_static_credential_when_using_legacy_gateway_token(
    tmp_path: Path,
) -> None:
    settings = replace(
        make_settings(tmp_path), gateway_token="long-lived-api-token", worker_count=0
    )
    app = create_app(settings)

    with TestClient(app) as client:
        assert client.get("/v1/models").status_code == 401
        assert (
            client.get(
                "/v1/models", headers={"Authorization": "Bearer long-lived-api-token"}
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/admin/bootstrap", headers={"x-gateway-token": "long-lived-api-token"}
            ).status_code
            == 200
        )


def test_should_authenticate_user_when_password_is_an_argon2_hash(
    tmp_path: Path,
) -> None:
    password_hash = PasswordHash.recommended().hash("hashed-password")
    settings = replace(
        make_settings(tmp_path),
        auth_password_hash=password_hash,
        auth_secret="test-secret",
        worker_count=0,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        assert client.post("/auth/login", json={"password": "wrong"}).status_code == 401
        assert (
            client.post("/auth/login", json={"password": "hashed-password"}).status_code
            == 200
        )


def test_should_retain_password_when_restarting_after_password_change(
    tmp_path: Path,
) -> None:
    settings = replace(
        make_settings(tmp_path),
        auth_password="old-password",
        auth_secret="test-secret",
        auth_api_key="long-lived-api-key",
        worker_count=0,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        assert (
            client.post("/auth/login", json={"password": "old-password"}).status_code
            == 200
        )
        changed = client.post(
            "/auth/password",
            json={
                "current_password": "old-password",
                "new_password": "new-password",
                "confirm_password": "new-password",
            },
        )
        assert changed.status_code == 200
        assert changed.json() == {"changed": True, "requires_login": True}
        assert client.get("/auth/session").status_code == 401
        assert (
            client.post("/auth/login", json={"password": "old-password"}).status_code
            == 401
        )
        assert (
            client.post("/auth/login", json={"password": "new-password"}).status_code
            == 200
        )
        assert (
            client.get(
                "/v1/models", headers={"Authorization": "Bearer long-lived-api-key"}
            ).status_code
            == 200
        )

    restarted_app = create_app(settings)
    with TestClient(restarted_app) as client:
        assert (
            client.post("/auth/login", json={"password": "new-password"}).status_code
            == 200
        )


def test_should_reject_change_when_current_password_is_wrong(tmp_path: Path) -> None:
    settings = replace(
        make_settings(tmp_path), auth_password="old-password", worker_count=0
    )
    app = create_app(settings)

    with TestClient(app) as client:
        changed = client.post(
            "/auth/password",
            json={
                "current_password": "wrong-password",
                "new_password": "new-password",
                "confirm_password": "new-password",
            },
        )
        assert changed.status_code == 401
        assert (
            client.post("/auth/login", json={"password": "old-password"}).status_code
            == 200
        )


def test_should_keep_managed_key_when_server_restarts(tmp_path: Path) -> None:
    settings = replace(
        make_settings(tmp_path),
        auth_password="admin-password",
        auth_secret="test-secret",
        auth_api_key="environment-api-key",
        worker_count=0,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        assert client.get("/auth/api-key/settings").status_code == 401
        assert (
            client.post("/auth/login", json={"password": "admin-password"}).status_code
            == 200
        )

        current = client.get("/auth/api-key/settings")
        assert current.status_code == 200
        assert current.json() == {
            "api_key": "environment-api-key",
            "configured": True,
            "managed": False,
            "key_type": "long_lived",
        }

        changed = client.post(
            "/auth/api-key/settings",
            json={"current_password": "admin-password", "api_key": "managed-api-key"},
        )
        assert changed.status_code == 200
        assert changed.json()["api_key"] == "managed-api-key"
        assert client.get("/auth/session").status_code == 200
        client.post("/auth/logout")
        assert (
            client.get(
                "/v1/models", headers={"Authorization": "Bearer environment-api-key"}
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/v1/models", headers={"Authorization": "Bearer managed-api-key"}
            ).status_code
            == 200
        )

        assert (
            client.post("/auth/login", json={"password": "admin-password"}).status_code
            == 200
        )
        returned = client.post("/auth/api-key", json={"password": "admin-password"})
        assert returned.status_code == 200
        assert returned.json()["api_key"] == "managed-api-key"

        invalid = client.post(
            "/auth/api-key/settings",
            json={
                "current_password": "admin-password",
                "api_key": "contains whitespace",
            },
        )
        assert invalid.status_code == 422

        wrong_password = client.post(
            "/auth/api-key/settings",
            json={"current_password": "wrong-password", "api_key": "another-key"},
        )
        assert wrong_password.status_code == 401

    restarted_app = create_app(settings)
    with TestClient(restarted_app) as client:
        assert (
            client.post("/auth/login", json={"password": "admin-password"}).status_code
            == 200
        )
        current = client.get("/auth/api-key/settings")
        assert current.status_code == 200
        assert current.json()["api_key"] == "managed-api-key"
        assert current.json()["managed"] is True
        client.post("/auth/logout")
        assert (
            client.get(
                "/v1/models", headers={"Authorization": "Bearer environment-api-key"}
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/v1/models", headers={"Authorization": "Bearer managed-api-key"}
            ).status_code
            == 200
        )


def test_should_enable_api_key_when_environment_has_no_key(tmp_path: Path) -> None:
    settings = replace(
        make_settings(tmp_path), auth_password="admin-password", worker_count=0
    )
    app = create_app(settings)

    with TestClient(app) as client:
        assert (
            client.post("/auth/login", json={"password": "admin-password"}).status_code
            == 200
        )
        assert client.get("/auth/api-key/settings").json()["configured"] is False
        changed = client.post(
            "/auth/api-key/settings",
            json={"current_password": "admin-password", "api_key": "new-api-key"},
        )
        assert changed.status_code == 200
        assert (
            client.get("/v1/models", headers={"X-API-Key": "new-api-key"}).status_code
            == 200
        )

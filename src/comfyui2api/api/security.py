"""Single-password browser sessions and long-lived API-key authentication.

The gateway intentionally has one operator identity rather than a user
directory. Password verification uses the open-source ``pwdlib`` package
(Argon2 when ``AUTH_PASSWORD_HASH`` is supplied), and browser sessions use a
signed ``itsdangerous`` cookie. API clients use the stable key configured by
``AUTH_API_KEY`` (or the legacy ``GATEWAY_TOKEN``). A key saved from the
security settings is persisted in ``auth.json`` and takes precedence over
environment configuration. ``/auth/token`` remains as a compatibility alias
that returns the configured long-lived key.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
from threading import RLock
from typing import Any

from fastapi import HTTPException, Request, Response, status

from comfyui2api.core.config import Settings

try:  # itsdangerous is a small, well-tested dependency used for signed cookies.
    from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
except ImportError:  # pragma: no cover - dependency is declared in pyproject.toml
    BadSignature = SignatureExpired = Exception  # type: ignore[assignment,misc]
    URLSafeTimedSerializer = None  # type: ignore[assignment,misc]


class AuthService:
    """Validate the configured single password, session cookie and API key."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._state_path = settings.data_dir / "auth.json"
        self._state_lock = RLock()
        self._configured_password = settings.auth_password
        self._configured_password_hash = settings.auth_password_hash
        self._password_managed = False
        self._managed_api_key: str | None = None
        self._session_version = 0
        self._load_persisted_state()
        self._password_hasher: Any | None = None
        self._serializer = self._build_serializer()

    def _load_persisted_state(self) -> None:
        """Load state managed from the security settings page, if present."""
        try:
            payload = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError, TypeError):
            return
        if not isinstance(payload, dict):
            return

        password_hash = payload.get("password_hash")
        if isinstance(password_hash, str) and password_hash.strip():
            self._configured_password = ""
            self._configured_password_hash = password_hash.strip()
            self._password_managed = True
        api_key = payload.get("api_key")
        if self._api_key_is_valid(api_key):
            self._managed_api_key = api_key
        session_version = payload.get("session_version", 0)
        if isinstance(session_version, int) and session_version >= 0:
            self._session_version = session_version

    def _persist_state(self, password_hash: str | None, api_key: str | None, session_version: int) -> None:
        """Atomically persist managed security state in the data volume."""
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(
            prefix=".auth-",
            suffix=".tmp",
            dir=self._state_path.parent,
            text=True,
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as temporary_file:
                payload: dict[str, Any] = {"session_version": session_version}
                if password_hash:
                    payload["password_hash"] = password_hash
                if api_key:
                    payload["api_key"] = api_key
                json.dump(payload, temporary_file, ensure_ascii=False)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            try:
                os.chmod(temporary_name, 0o600)
            except OSError:
                pass
            os.replace(temporary_name, self._state_path)
        except Exception:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass
            raise

    @property
    def required(self) -> bool:
        return bool(self.api_key or self._configured_password or self._configured_password_hash)

    def _static_api_tokens(self) -> tuple[str, ...]:
        if self._managed_api_key:
            return (self._managed_api_key,)
        return tuple(
            token
            for token in (
                self.settings.auth_api_key,
                self.settings.auth_api_token,
                self.settings.gateway_token,
            )
            if token
        )

    @property
    def api_key(self) -> str | None:
        """Return the active stable API key without generating one."""
        return next(iter(self._static_api_tokens()), None)

    @property
    def api_key_managed(self) -> bool:
        """Whether the active API key was saved from the security settings."""
        return self._managed_api_key is not None

    @staticmethod
    def _api_key_is_valid(value: object) -> bool:
        return isinstance(value, str) and bool(value) and not any(character.isspace() for character in value)

    def _build_serializer(self) -> Any:
        if URLSafeTimedSerializer is None:
            return None
        # Falling back to a hash of the configured credential keeps local
        # setups easy to start while AUTH_SECRET remains the recommended
        # stable deployment secret.
        seed = (
            self.settings.auth_secret
            or self._configured_password_hash
            or self._configured_password
            or self.settings.auth_api_key
            or self.settings.auth_api_token
            or self.settings.gateway_token
            or self.settings.service_name
        )
        secret = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        return URLSafeTimedSerializer(
            secret,
            salt="comfyui2api-auth-v1",
            signer_kwargs={"digest_method": hashlib.sha256},
        )

    def _password_hash(self) -> Any:
        if self._password_hasher is None:
            try:
                from pwdlib import PasswordHash
            except ImportError as exc:  # pragma: no cover - installation error
                raise RuntimeError(
                    "AUTH_PASSWORD_HASH 需要安装 pwdlib[argon2]，请重新安装项目依赖"
                ) from exc
            self._password_hasher = PasswordHash.recommended()
        return self._password_hasher

    def verify_login_password(self, password: str) -> bool:
        """Verify the one configured login password without exposing it."""
        candidate = str(password or "")
        if not candidate:
            return False
        if self._configured_password_hash:
            try:
                if bool(self._password_hash().verify(candidate, self._configured_password_hash)):
                    return True
            except Exception:
                # A malformed or unsupported hash must not prevent a valid
                # explicitly configured fallback credential from working.
                pass
        if self._configured_password and hmac.compare_digest(candidate, self._configured_password):
            return True
        # Backward compatibility: a deployment may use a static API token as
        # the browser credential too. This also keeps the old GATEWAY_TOKEN
        # deployment usable without introducing a second secret.
        if self._password_managed:
            return False
        return any(hmac.compare_digest(candidate, token) for token in self._static_api_tokens())

    def _static_token_matches(self, token: str) -> bool:
        return any(hmac.compare_digest(token, expected) for expected in self._static_api_tokens())

    def issue_session(self) -> str:
        if self._serializer is None:  # pragma: no cover - dependency declaration guard
            raise RuntimeError("认证依赖 itsdangerous 未安装")
        return str(
            self._serializer.dumps(
                {"sub": "admin", "kind": "session", "session_version": self._session_version}
            )
        )

    def _signed_token_valid(self, token: str, kind: str) -> bool:
        if not token or self._serializer is None:
            return False
        try:
            payload = self._serializer.loads(token, max_age=self.settings.auth_session_ttl_seconds)
        except (BadSignature, SignatureExpired, TypeError, ValueError):
            return False
        return (
            isinstance(payload, dict)
            and payload.get("sub") == "admin"
            and payload.get("kind") == kind
            and payload.get("session_version", 0) == self._session_version
        )

    def change_password(self, password: str) -> None:
        """Hash and persist a new password, invalidating existing sessions."""
        candidate = str(password or "")
        if not candidate:
            raise ValueError("新密码不能为空")
        with self._state_lock:
            next_hash = str(self._password_hash().hash(candidate))
            next_version = self._session_version + 1
            self._persist_state(next_hash, self._managed_api_key, next_version)
            self._configured_password = ""
            self._configured_password_hash = next_hash
            self._password_managed = True
            self._session_version = next_version
            self._serializer = self._build_serializer()

    def change_api_key(self, api_key: str) -> None:
        """Persist a new API key and make it the only active API credential."""
        candidate = str(api_key or "")
        if not candidate:
            raise ValueError("API Key 不能为空")
        if any(character.isspace() for character in candidate):
            raise ValueError("API Key 不能包含空白字符")
        with self._state_lock:
            password_hash = self._configured_password_hash if self._password_managed else None
            self._persist_state(password_hash, candidate, self._session_version)
            self._managed_api_key = candidate

    def bearer_valid(self, token: str) -> bool:
        return self._static_token_matches(token)

    def session_valid(self, token: str) -> bool:
        return self._signed_token_valid(token, "session")

    def request_authenticated(self, request: Request) -> bool:
        if not self.required:
            return True

        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and self.bearer_valid(token.strip()):
            return True

        gateway_token = request.headers.get("x-gateway-token", "").strip()
        if gateway_token and self.bearer_valid(gateway_token):
            return True

        api_key = request.headers.get("x-api-key", "").strip()
        if api_key and self.bearer_valid(api_key):
            return True

        cookie = request.cookies.get(self.settings.auth_cookie_name, "")
        return self.session_valid(cookie)

    def require(self, request: Request) -> None:
        if self.request_authenticated(request):
            return
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "需要登录或提供有效的长期 API Key"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    def set_session_cookie(self, response: Response) -> None:
        response.set_cookie(
            key=self.settings.auth_cookie_name,
            value=self.issue_session(),
            max_age=self.settings.auth_session_ttl_seconds,
            httponly=True,
            secure=self.settings.auth_cookie_secure,
            samesite="lax",
            path="/",
        )

    def clear_session_cookie(self, response: Response) -> None:
        response.delete_cookie(key=self.settings.auth_cookie_name, path="/")


def auth_service(request: Request, settings: Settings | None = None) -> AuthService:
    """Return the lifespan-owned service, with a safe fallback for unit calls."""
    service = getattr(request.app.state, "auth", None)
    if service is not None:
        return service
    return AuthService(settings or request.app.state.settings)


def require_auth(request: Request, settings: Settings | None = None) -> None:
    auth_service(request, settings).require(request)

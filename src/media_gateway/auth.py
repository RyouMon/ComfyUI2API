"""Single-password browser sessions and long-lived API-key authentication.

The gateway intentionally has one operator identity rather than a user
directory. Password verification uses the open-source ``pwdlib`` package
(Argon2 when ``AUTH_PASSWORD_HASH`` is supplied), and browser sessions use a
signed ``itsdangerous`` cookie. API clients use the stable key configured by
``AUTH_API_KEY`` (or the legacy ``GATEWAY_TOKEN``); ``/auth/token`` remains as
a compatibility alias that returns that configured long-lived key.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from fastapi import HTTPException, Request, Response, status

from .config import Settings

try:  # itsdangerous is a small, well-tested dependency used for signed cookies.
    from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
except ImportError:  # pragma: no cover - dependency is declared in pyproject.toml
    BadSignature = SignatureExpired = Exception  # type: ignore[assignment,misc]
    URLSafeTimedSerializer = None  # type: ignore[assignment,misc]


class AuthService:
    """Validate the configured single password, session cookie and API key."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._serializer = self._build_serializer()
        self._password_hasher: Any | None = None

    @property
    def required(self) -> bool:
        return self.settings.gateway_auth_enabled

    def _static_api_tokens(self) -> tuple[str, ...]:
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
        """Return the configured stable API key without generating one."""
        return next(iter(self._static_api_tokens()), None)

    def _build_serializer(self) -> Any:
        if URLSafeTimedSerializer is None:
            return None
        # Falling back to a hash of the configured credential keeps local
        # setups easy to start while AUTH_SECRET remains the recommended
        # stable deployment secret.
        seed = (
            self.settings.auth_secret
            or self.settings.auth_password_hash
            or self.settings.auth_password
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
        if self.settings.auth_password_hash:
            try:
                if bool(self._password_hash().verify(candidate, self.settings.auth_password_hash)):
                    return True
            except Exception:
                # A malformed or unsupported hash must not prevent a valid
                # explicitly configured fallback credential from working.
                pass
        if self.settings.auth_password and hmac.compare_digest(candidate, self.settings.auth_password):
            return True
        # Backward compatibility: a deployment may use a static API token as
        # the browser credential too. This also keeps the old GATEWAY_TOKEN
        # deployment usable without introducing a second secret.
        return any(hmac.compare_digest(candidate, token) for token in self._static_api_tokens())

    def _static_token_matches(self, token: str) -> bool:
        return any(hmac.compare_digest(token, expected) for expected in self._static_api_tokens())

    def issue_session(self) -> str:
        if self._serializer is None:  # pragma: no cover - dependency declaration guard
            raise RuntimeError("认证依赖 itsdangerous 未安装")
        return str(self._serializer.dumps({"sub": "admin", "kind": "session"}))

    def _signed_token_valid(self, token: str, kind: str) -> bool:
        if not token or self._serializer is None:
            return False
        try:
            payload = self._serializer.loads(token, max_age=self.settings.auth_session_ttl_seconds)
        except (BadSignature, SignatureExpired, TypeError, ValueError):
            return False
        return isinstance(payload, dict) and payload.get("sub") == "admin" and payload.get("kind") == kind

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

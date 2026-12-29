"""URL normalization shared by connection settings and upstream clients."""
from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def canonical_url(value: str) -> str:
    """Normalize a ComfyUI base URL, retaining any reverse proxy path."""
    value = value.strip() if isinstance(value, str) else value
    if not isinstance(value, str) or any(c.isspace() for c in value):
        raise ValueError("ComfyUI 地址必须是完整的 HTTP 或 HTTPS 地址")
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError as exc:
        raise ValueError("ComfyUI 地址或端口无效") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("ComfyUI 地址必须是完整的 HTTP 或 HTTPS 地址")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("地址不能包含账号、密码、查询参数或片段；请单独填写 Token")
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def canonical_proxy_url(value: str) -> str:
    """Validate an optional HTTP(S) proxy without accepting embedded credentials."""
    value = str(value or "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError as exc:
        raise ValueError("代理地址或端口无效") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("代理地址必须是 HTTP 或 HTTPS 地址")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in {"", "/"}:
        raise ValueError("代理地址不能包含账号、密码、路径、查询参数或片段")
    return urlunsplit((parts.scheme, parts.netloc.lower(), "", "", ""))

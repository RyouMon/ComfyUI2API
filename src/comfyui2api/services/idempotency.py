"""The production v1 contract shared by image and video clients."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any
from urllib.parse import urlparse

_GATEWAY_LOCAL_MEDIA_PATH_RE = re.compile(
    r"^/(?:admin/chat/sessions/[^/]+/messages/[^/]+/media/.+|v1/tasks/[A-Za-z0-9_-]+/(?:outputs|inputs)/[A-Za-z0-9_-]+)$"
)
_FINGERPRINT_VERSION = 2


def _origin_key(url: str) -> tuple[str, str, int] | None:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError:
        return None
    return scheme, parsed.hostname.lower(), port


def gateway_origins(base_url: str, headers) -> list[str]:
    base = base_url.rstrip("/")
    origins = [base]
    fwd_host = (headers.get("x-forwarded-host") or "").split(",")[0].strip()
    fwd_proto = (headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_host:
        scheme = fwd_proto if fwd_proto in {"http", "https"} else urlparse(base).scheme
        origins.append(f"{scheme}://{fwd_host}")
    elif fwd_proto in {"http", "https"}:
        parsed = urlparse(base)
        if parsed.netloc:
            origins.append(f"{fwd_proto}://{parsed.netloc}")
    return origins


def _canonicalize_media_url(url: str, origin_keys: set[tuple[str, str, int]]) -> str:
    if not isinstance(url, str) or not origin_keys:
        return url
    key = _origin_key(url)
    if key is None or key not in origin_keys:
        return url
    parsed = urlparse(url)
    if not _GATEWAY_LOCAL_MEDIA_PATH_RE.fullmatch(parsed.path):
        return url
    suffix = f"?{parsed.query}" if parsed.query else ""
    return f"gateway-local:{parsed.path}{suffix}"


def _canonicalize_media_source(source: Any, origin_keys: set[tuple[str, str, int]]) -> Any:
    if isinstance(source, dict) and isinstance(source.get("url"), str):
        canonical = _canonicalize_media_url(source["url"], origin_keys)
        if canonical != source["url"]:
            return {**source, "url": canonical}
    return source


def _canonicalize_request_for_fingerprint(raw: dict[str, Any], gateway_origins: list[str]) -> dict[str, Any]:
    origin_keys = {k for origin in gateway_origins if (k := _origin_key(origin)) is not None}
    if not origin_keys:
        return raw
    data = copy.deepcopy(raw)
    if isinstance(data.get("images"), list):
        data["images"] = [_canonicalize_media_source(item, origin_keys) for item in data["images"]]
    if "mask" in data:
        data["mask"] = _canonicalize_media_source(data["mask"], origin_keys)
    if isinstance(data.get("content"), list):
        for item in data["content"]:
            _canonicalize_content(item, origin_keys)
    return data


def _canonicalize_content(item, origin_keys):
    if not isinstance(item, dict):
        return
    for key in ("image_url", "video_url", "audio_url"):
        if key in item:
            item[key] = _canonicalize_media_source(item[key], origin_keys)



def _json_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _request_fingerprint(raw: dict[str, Any], gateway_origins: list[str]) -> str:
    return _json_sha256(_canonicalize_request_for_fingerprint(raw, gateway_origins))


def _fingerprint_matches(existing_request: dict[str, Any], canonical_fp: str, raw_fp: str) -> bool:
    stored = existing_request.get("client_request_fingerprint")
    if existing_request.get("client_request_fingerprint_version") == _FINGERPRINT_VERSION:
        return stored == canonical_fp
    if stored == canonical_fp or stored == raw_fp:
        return True
    original = existing_request.get("original_request")
    origin = existing_request.get("gateway_origin") or ""
    if isinstance(original, dict) and origin:
        return _request_fingerprint(original, [origin]) == canonical_fp
    return False

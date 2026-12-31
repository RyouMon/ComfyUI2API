from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import io
import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx
from PIL import Image

from comfyui2api.core.config import Settings
from comfyui2api.core.exceptions import MediaInputError
from comfyui2api.core.paths import inside as _inside
from comfyui2api.core.paths import task_input_path

_MEDIA_FIELDS = ("images", "videos", "audios")
_DEFAULT_MIME = {
    "images": "image/png",
    "videos": "video/mp4",
    "audios": "audio/wav",
}
_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
}


def _safe_name(value: Any, default: str) -> str:
    raw = Path(str(value or "")).name
    raw = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._")
    return raw or default


def _mime_from_name(name: str, fallback: str) -> str:
    guessed, _ = mimetypes.guess_type(name)
    return guessed or fallback


def _extension(mime_type: str, name: str, fallback: str) -> str:
    existing = Path(name).suffix.lower()
    if existing and re.fullmatch(r"\.[a-z0-9]{1,8}", existing):
        return existing
    return _EXTENSIONS.get(mime_type.lower(), fallback)


def _decode_base64(data: str, declared_mime: str) -> tuple[bytes, str]:
    value = data.strip()
    mime_type = declared_mime.strip() if declared_mime else ""
    if value.startswith("data:"):
        header, separator, encoded = value.partition(",")
        if not separator or ";base64" not in header.lower():
            raise MediaInputError("只支持 base64 或 data URL 的媒体输入")
        mime_type = header[5:].split(";", 1)[0].strip() or mime_type
        value = encoded
    if not value:
        raise MediaInputError("媒体 base64 数据为空")
    try:
        payload = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MediaInputError("媒体 base64 数据无效") from exc
    return payload, mime_type


def _stored_ref(
    path: Path, task_dir: Path, mime_type: str, name: str
) -> dict[str, str]:
    return {
        "type": "file",
        "path": path.relative_to(task_dir).as_posix(),
        "mime_type": mime_type,
        "name": name,
    }


def _inline_data(value: Any) -> tuple[str, str] | None:
    """Return an inline media string and its declared MIME type, if present."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate.startswith("data:") or ";base64," not in candidate[:256].lower():
        return None
    header = candidate[5:].split(",", 1)[0]
    mime_type = header.split(";", 1)[0].strip().lower()
    return candidate, mime_type


def _inline_ref_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _write_inline_media(
    value: str,
    *,
    task_dir: Path,
    relative_name: str,
    declared_mime: str = "",
    name: str = "",
    fingerprint: bool = False,
) -> dict[str, str]:
    payload, embedded_mime = _decode_base64(value, declared_mime)
    mime_type = embedded_mime or declared_mime or "application/octet-stream"
    safe = _safe_name(name, Path(relative_name).stem)
    extension = _extension(mime_type, safe, Path(relative_name).suffix or ".bin")
    relative = Path(relative_name).with_suffix(extension)
    destination = task_dir / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".tmp")
    temp.write_bytes(payload)
    temp.replace(destination)
    ref = _stored_ref(destination, task_dir, mime_type, safe)
    if fingerprint:
        ref["sha256"] = hashlib.sha256(payload).hexdigest()
    return ref


def _media_field(field: str, key: str) -> str:
    child_field = field
    if key in _MEDIA_FIELDS:
        child_field = key
    elif key in {
        "image_url",
        "image",
        "mask",
        "first_frame",
        "last_frame",
        "firstFrame",
        "lastFrame",
    }:
        child_field = "images"
    elif key in {"video_url", "video"}:
        child_field = "videos"
    elif key in {"audio_url", "audio"}:
        child_field = "audios"
    return child_field


def _inline_object(value: dict, field: str, index: int, ref_for) -> dict | None:
    kind = str(value.get("type") or "").strip().lower()
    if kind == "base64" and isinstance(value.get("data"), str):
        return ref_for(
            value["data"],
            field=field,
            index=index,
            declared_mime=str(value.get("mimeType") or value.get("mime_type") or ""),
            name=str(value.get("name") or ""),
        )
    # Public API requests use {url: data:...}; normalized image requests
    # have already become {type: base64}, but old rows may contain both.
    if isinstance(value.get("url"), str) and _inline_data(value["url"]):
        inline = value["url"]
        ref = ref_for(
            inline, field=field, index=index, name=str(value.get("name") or "")
        )
        return ref
    return None


def externalize_inline_media(
    request: dict[str, Any], settings: Settings, task_id: str, *, fingerprint: bool = False
) -> dict[str, Any]:
    """Move inline data URLs out of a request before it is persisted in SQLite.

    URL inputs remain URLs and are downloaded by ``materialize_request`` in the
    worker. Inline payloads are decoded once into ``tasks/<id>/inputs`` and every
    occurrence in the normalized request and original API request is replaced by
    the same relative file reference. Invalid inline data is replaced with a
    marker so the task can still be durably accepted and fail through the normal
    preparation stage without putting the payload in the database.
    """
    task_dir = settings.task_dir(task_id)
    input_dir = task_dir / "inputs"
    input_dir.mkdir(parents=True, exist_ok=True)
    result = copy.deepcopy(request)
    refs: dict[str, dict[str, str]] = {}
    errors: list[str] = []
    counters = {field: 0 for field in _MEDIA_FIELDS}

    def ref_for(
        value: str, *, field: str, index: int, declared_mime: str = "", name: str = ""
    ) -> dict[str, str]:
        key = _inline_ref_key(value)
        if key in refs:
            return dict(refs[key])
        counters[field] += 1
        try:
            ref = _write_inline_media(
                value,
                task_dir=task_dir,
                relative_name=f"inputs/{field[:-1]}-{counters[field]:02d}",
                declared_mime=declared_mime,
                name=name or f"{field[:-1]}-{index}",
                fingerprint=fingerprint,
            )
        except MediaInputError as exc:
            errors.append(str(exc))
            return {"type": "invalid", "error": str(exc)}
        refs[key] = ref
        return dict(ref)

    def transform(value: Any, *, field: str = "images", index: int = 1) -> Any:
        if isinstance(value, list):
            return [
                transform(item, field=field, index=position)
                for position, item in enumerate(value, 1)
            ]
        if isinstance(value, dict):
            ref = _inline_object(value, field, index, ref_for)
            if ref is not None:
                return ref
            transformed: dict[str, Any] = {}
            for key, item in value.items():
                child_field = _media_field(field, key)
                transformed[key] = transform(item, field=child_field, index=index)
            return transformed
        inline = _inline_data(value)
        if inline:
            return ref_for(
                inline[0],
                field=field,
                index=index,
                declared_mime=inline[1],
                name=f"{field[:-1]}-{index}",
            )
        return value

    for field in _MEDIA_FIELDS:
        entries = result.get(field)
        if isinstance(entries, list):
            result[field] = [
                transform(item, field=field, index=index)
                for index, item in enumerate(entries, 1)
            ]
    # Frames are aliases of image entries in normalized requests. Transforming
    # them independently still reuses the content-hash reference.
    for field in ("first_frame", "last_frame", "firstFrame", "lastFrame", "mask"):
        if field in result and result[field] is not None:
            result[field] = transform(result[field], field="images", index=1)
    if "original_request" in result:
        result["original_request"] = transform(
            result["original_request"], field="images", index=1
        )
    # Legacy request-log rows store the public API body at the root rather than
    # under ``original_request``. Walk the remaining structure so those rows
    # are migrated as well.
    result = transform(result, field="images", index=1)
    if errors:
        result["inline_media_error"] = errors[0]
    return result


def _stored_output(store, match, settings: Settings) -> tuple[bytes, str]:
    row = store.get(match[1])
    if not row or row.get("deleted"):
        raise MediaInputError("引用的任务不存在或已删除")
    asset = next(
        (
            a
            for a in (row.get("output") or {}).get("assets", [])
            if a.get("id") == match[2]
        ),
        None,
    )
    if not asset:
        raise MediaInputError("引用的任务产物尚未完成或不存在")
    folder = settings.task_dir(row["id"])
    path = (folder / asset["path"]).resolve()
    if not _inside(path, folder) or not path.is_file():
        raise MediaInputError("引用的任务产物文件不存在")
    return path.read_bytes(), asset["mime_type"]


def _stored_input(store, input_match, settings: Settings) -> tuple[bytes, str]:
    row = store.get(input_match[1])
    if not row or row.get("deleted"):
        raise MediaInputError("引用的任务不存在或已删除")
    entries = (row.get("request") or {}).get(input_match[2] + "s") or []
    idx = int(input_match[3]) - 1
    if (
        idx >= len(entries)
        or not isinstance(entries[idx], dict)
        or entries[idx].get("type") != "file"
    ):
        raise MediaInputError("引用的任务输入素材不存在")
    folder = settings.task_dir(row["id"])
    path = task_input_path(folder, entries[idx])
    return path.read_bytes(), str(
        entries[idx].get("mime_type") or _DEFAULT_MIME[input_match[2] + "s"]
    )


def local_output(url: str, origin: str, settings: Settings, store):
    """Resolve this gateway's own outputs or persisted inputs without HTTP loopback."""
    parsed, gateway = urlparse(url), urlparse(origin)
    if not store or (parsed.scheme, parsed.netloc) != (gateway.scheme, gateway.netloc):
        return None
    match = re.fullmatch(
        r"/v1/tasks/([A-Za-z0-9_-]+)/outputs/([A-Za-z0-9_-]+)", parsed.path
    )
    if match:
        return _stored_output(store, match, settings)
    input_match = re.fullmatch(
        r"/v1/tasks/([A-Za-z0-9_-]+)/inputs/(image|video|audio)-([1-9][0-9]*)",
        parsed.path,
    )
    if input_match:
        return _stored_input(store, input_match, settings)
    return None


def local_chat_media(url: str, origin: str, settings: Settings, admin):
    """Read a persisted chat attachment without an authenticated HTTP hop."""
    if not admin:
        return None
    parsed, gateway = urlparse(url), urlparse(origin)
    if (parsed.scheme, parsed.netloc) != (gateway.scheme, gateway.netloc):
        return None
    match = re.fullmatch(
        r"/admin/chat/sessions/([^/]+)/messages/([^/]+)/media/(.+)",
        parsed.path,
    )
    if not match:
        return None
    session_id, message_id, artifact = (unquote(value) for value in match.groups())
    path = admin.chat_media_path(session_id, message_id, artifact, settings)
    if path is None:
        raise MediaInputError("引用的会话素材不存在")
    return path.read_bytes(), _mime_from_name(path.name, "application/octet-stream")


@dataclass(frozen=True)
class _MediaContext:
    client: httpx.AsyncClient
    settings: Settings
    task_dir: Path
    origin: str
    store: Any
    chat_admin: Any


def _media_entry(raw, field: str, index: int) -> tuple[dict, str, str, str]:
    if isinstance(raw, str):
        raw = {"type": "url", "url": raw}
    if not isinstance(raw, dict):
        raise MediaInputError(f"{field}[{index}] 不是有效的媒体对象")
    kind = str(raw.get("type") or "").strip().lower()
    name = _safe_name(raw.get("name"), f"{field[:-1]}-{index}")
    declared_mime = (
        str(raw.get("mimeType") or raw.get("mime_type") or "").strip().lower()
    )
    return raw, kind, name, declared_mime


def _file_payload(
    raw: dict, field: str, index: int, task_dir: Path, declared_mime: str, name: str
) -> tuple[bytes, str]:
    relative = Path(str(raw.get("path") or ""))
    source = (task_dir / relative).resolve()
    if not _inside(source, task_dir) or not source.is_file():
        raise MediaInputError(f"{field}[{index}] 的本地任务文件不存在")
    payload = source.read_bytes()
    mime_type = declared_mime or _mime_from_name(name, _DEFAULT_MIME[field])
    return payload, mime_type


async def _url_payload(
    raw: dict,
    field: str,
    index: int,
    context: _MediaContext,
    declared_mime: str,
    name: str,
) -> tuple[bytes, str, str]:
    url = str(raw.get("url") or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise MediaInputError(f"{field}[{index}] 的 URL 必须是 HTTP(S) 地址")
    local = local_output(url, context.origin, context.settings, context.store)
    if local is None:
        local = local_chat_media(
            url, context.origin, context.settings, context.chat_admin
        )
    if local is not None:
        payload, response_mime = local
    else:
        try:
            response = await context.client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise MediaInputError(
                f"下载 {field}[{index}] 失败：{parsed.netloc}"
            ) from exc
        payload = response.content
        response_mime = (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        )
    mime_type = (
        declared_mime or response_mime or _mime_from_name(name, _DEFAULT_MIME[field])
    )
    if name == f"{field[:-1]}-{index}":
        name = _safe_name(Path(parsed.path).name, name)
    return payload, mime_type, name


async def _read_media(
    raw: dict,
    field: str,
    index: int,
    context: _MediaContext,
    declared_mime: str,
    name: str,
    kind: str,
) -> tuple[bytes, str, str]:
    if kind == "file":
        payload, mime_type = _file_payload(
            raw, field, index, context.task_dir, declared_mime, name
        )
    elif kind == "invalid":
        raise MediaInputError(str(raw.get("error") or f"{field}[{index}] 媒体输入无效"))
    elif kind == "url":
        payload, mime_type, name = await _url_payload(
            raw, field, index, context, declared_mime, name
        )
    elif kind == "base64":
        raw_data = raw.get("data")
        if not isinstance(raw_data, str):
            raise MediaInputError(f"{field}[{index}] 缺少 base64 data")
        payload, embedded_mime = _decode_base64(raw_data, declared_mime)
        mime_type = embedded_mime or _mime_from_name(name, _DEFAULT_MIME[field])
    else:
        raise MediaInputError(f"{field}[{index}] 只支持 url、base64 或内部 file 类型")
    return payload, mime_type, name


def _validate_payload(payload: bytes, field: str, index: int) -> None:
    if not payload:
        raise MediaInputError(f"{field}[{index}] 内容为空")
    if field == "images":
        try:
            with Image.open(io.BytesIO(payload)) as image:
                image.verify()
        except Exception as exc:
            raise MediaInputError(f"{field}[{index}] 不是可解码的图片") from exc


async def materialize_request(
    request: dict[str, Any],
    settings: Settings,
    task_id: str,
    *,
    store=None,
    chat_admin=None,
) -> dict[str, Any]:
    """Download/decode request media into the task directory for restart-safe execution."""
    task_dir = settings.task_dir(task_id)
    input_dir = task_dir / "inputs"
    input_dir.mkdir(parents=True, exist_ok=True)
    normalized = {
        key: value for key, value in request.items() if key not in _MEDIA_FIELDS
    }
    total_bytes = 0
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(settings.comfyui_timeout_seconds),
        follow_redirects=True,
        trust_env=False,
    ) as client:
        context = _MediaContext(
            client,
            settings,
            task_dir,
            request.get("gateway_origin", ""),
            store,
            chat_admin,
        )
        for field in _MEDIA_FIELDS:
            entries = request.get(field) or []
            if not isinstance(entries, list):
                raise MediaInputError(f"{field} 必须是数组")
            stored: list[dict[str, str]] = []
            for index, raw in enumerate(entries, start=1):
                raw, kind, name, declared_mime = _media_entry(raw, field, index)
                payload, mime_type, name = await _read_media(
                    raw, field, index, context, declared_mime, name, kind
                )
                _validate_payload(payload, field, index)
                total_bytes += len(payload)
                if total_bytes > settings.max_media_bytes:
                    raise MediaInputError(
                        f"本次参考素材总大小超过限制（{settings.max_media_bytes // 1024 // 1024} MiB）"
                    )
                extension = _extension(
                    mime_type,
                    name,
                    {"images": ".bin", "videos": ".mp4", "audios": ".wav"}[field],
                )
                destination = input_dir / f"{field[:-1]}-{index:02d}{extension}"
                destination.write_bytes(payload)
                stored.append(_stored_ref(destination, task_dir, mime_type, name))
            normalized[field] = stored
    # Explicit frame fields alias entries in images; keep only stored references.
    if request.get("first_frame") is not None:
        normalized["first_frame"] = normalized["images"][0]
    if request.get("last_frame") is not None:
        normalized["last_frame"] = normalized["images"][-1]
    _require_stored_reference(normalized)
    return normalized


def _require_stored_reference(normalized: dict[str, Any]) -> None:
    if normalized.get("mode") != "reference":
        return
    if not (
        normalized.get("images") or normalized.get("videos") or normalized.get("audios")
    ):
        raise MediaInputError("参考模式至少需要提供一个参考素材")

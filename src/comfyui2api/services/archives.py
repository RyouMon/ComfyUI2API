from __future__ import annotations

import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from comfyui2api.core.audit import enrich_detail, safe_json
from comfyui2api.core.config import Settings


def _archive_component(value: str, fallback: str) -> str:
    candidate = str(value or "").strip()
    if candidate not in {".", ".."} and re.fullmatch(r"[A-Za-z0-9_.-]+", candidate):
        return candidate
    digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:16]
    return f"{fallback}-{digest}"


def _archive_json(value: Any) -> bytes:
    return json.dumps(safe_json(value), ensure_ascii=False, indent=2, default=str).encode("utf-8")


def _task_archive_folder(settings: Settings, task_id: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(task_id or "")):
        return None
    tasks_root = (settings.data_dir / "tasks").resolve()
    folder = (tasks_root / task_id).resolve()
    try:
        folder.relative_to(tasks_root)
    except ValueError:
        return None
    return folder if folder.is_dir() else None


def _write_task_archive_files(archive: zipfile.ZipFile, folder: Path, prefix: str) -> list[str]:
    names: list[str] = []
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(folder)
        except ValueError:
            continue
        archive_name = f"{prefix}/{relative.as_posix()}"
        archive.write(resolved, archive_name)
        names.append(archive_name)
    return names



def export_logs(settings, admin, store, records):
    export_dir = settings.data_dir / "logs"
    export_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix="request-logs-",
        suffix=".zip",
        dir=export_dir,
        delete=False,
    ) as temporary:
        archive_path = Path(temporary.name)

    manifest: list[dict[str, Any]] = []
    data_root = settings.data_dir.resolve()
    try:
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for record in records:
                entry = _archive_record(archive, record, settings, admin, store, data_root)
                manifest.append(entry)
            archive.writestr(
                "manifest.json",
                _archive_json({"version": 1, "requests": manifest}),
            )
    except Exception:
        archive_path.unlink(missing_ok=True)
        raise

    return archive_path


def _archive_record(archive, record, settings, admin, store, data_root):
    log_id = str(record["id"])
    prefix = f"requests/{_archive_component(log_id, 'request')}"
    archive.writestr(f"{prefix}/request-log.json", _archive_json(record))
    task_id = str(record.get("task_id") or "").strip()
    task = store.get(task_id) if task_id else None
    file_names: list[str] = []
    task_payload = dict(task) if task is not None else None
    if task_payload is not None:
        _legacy_video(task_payload, data_root, archive, prefix, file_names)
        archive.writestr(f"{prefix}/task.json", _archive_json(task_payload))
        archive.writestr(
            f"{prefix}/events.json",
            _archive_json(store.events(task_id)),
        )
        folder = _task_archive_folder(settings, task_id)
        if folder is not None:
            file_names.extend(_write_task_archive_files(archive, folder, f"{prefix}/files/task"))

    detail = admin.get_request_log(log_id)
    if detail is not None:
        if task_payload is not None:
            detail["task"] = task_payload
        detail = enrich_detail(detail, settings.data_dir)
        if task_id:
            detail["events"] = store.events(task_id)
        archive.writestr(f"{prefix}/detail.json", _archive_json(detail))

    return {"request_log_id": log_id, "task_id": task_id or None, "files": file_names}


def _legacy_video(task_payload, data_root, archive, prefix, file_names):
    video_path = task_payload.get("video_path")
    if video_path:
        legacy_path = Path(str(video_path))
        if not legacy_path.is_absolute():
            legacy_path = data_root / legacy_path
        legacy_path = legacy_path.resolve()
        try:
            legacy_relative = legacy_path.relative_to(data_root)
        except ValueError:
            task_payload["video_path"] = None
        else:
            task_payload["video_path"] = legacy_relative.as_posix()
            if legacy_path.is_file() and not legacy_path.is_symlink():
                archive_name = f"{prefix}/files/legacy/{legacy_relative.as_posix()}"
                archive.write(legacy_path, archive_name)
                file_names.append(archive_name)

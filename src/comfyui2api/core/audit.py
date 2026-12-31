from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

_SECRET_KEYS = {
    "api_key",
    "apikey",
    "comfyui_token",
    "gateway_token",
    "authorization",
    "password",
    "bearer_token",
    "access_token",
}


def _safe_object(value: dict) -> dict:
    result = {}
    for key, item in value.items():
        if key.lower() in _SECRET_KEYS:
            result[key] = "[REDACTED]" if item else ""
        elif key == "data" and value.get("type") == "base64" and isinstance(item, str):
            result[key] = f"[媒体数据，{len(item)} 个 base64 字符；使用素材预览查看]"
        else:
            result[key] = safe_json(item)
    return result


def safe_json(value: Any) -> Any:
    """Audit views retain content but never inline media bytes or credentials."""
    if isinstance(value, dict):
        return _safe_object(value)
    if isinstance(value, list):
        return [safe_json(item) for item in value]
    if isinstance(value, str):
        if value.startswith("data:") and ";base64," in value[:150]:
            return "[内嵌媒体；使用素材预览查看]"
        # Old logs include workflow graphs serialized as strings.
        if value.strip().startswith(("{", "[")):
            try:
                return safe_json(json.loads(value))
            except (ValueError, TypeError):
                pass
    return value


def read_json(path: Path) -> Any:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    return None


def _asset_summaries(assets: list) -> list[dict]:
    result = []
    for asset in assets:
        if isinstance(asset, dict) and asset.get("id") and asset.get("type"):
            result.append({key: value for key, value in asset.items() if key != "path"})
    return result


def task_outputs(task_id: str, task: dict[str, Any]) -> list[dict[str, Any]]:
    """Describe saved assets without exposing storage paths, including legacy videos."""
    output = task.get("output")
    assets = output.get("assets") if isinstance(output, dict) else None
    if isinstance(assets, list) and assets:
        return _asset_summaries(assets)
    if (
        task.get("status") == "completed"
        and task.get("video_path")
        and task.get("object", "video") == "video"
    ):
        return [
            {
                "id": "output-1",
                "type": "video",
                "role": "primary",
                "url": f"/v1/tasks/{task_id}/outputs/output-1",
                "filename": f"{task_id}.mp4",
                "mime_type": "video/mp4",
                "duration": task.get("seconds"),
            }
        ]
    return []


def _task_artifacts(
    detail: dict, task: dict, task_id: str, data_dir: Path, actual: dict
) -> None:
    folder = data_dir / "tasks" / task_id
    base = f"/admin/tasks/{task_id}/files/"
    detail["understanding"] = read_json(folder / "understanding" / "manifest.json")
    detail["ir_trace"] = read_json(folder / "ir_trace.json")
    graph = read_json(folder / "workflow.json")
    metadata = read_json(folder / "workflow_metadata.json")
    bound_fields = []
    for binding in actual.get("workflow_input_bindings") or []:
        node_id, field = binding.get("node_id"), binding.get("field")
        node = (graph or {}).get(str(node_id), {})
        bound_fields.append({**binding, "value": node.get("inputs", {}).get(field)})
    detail["comfyui"] = {
        "instance_id": actual.get("comfyui_instance_id"),
        "instance_name": actual.get("comfyui_instance_name"),
        "address": actual.get("comfyui_url"),
        "prompt_id": task.get("comfy_prompt_id"),
        "workflow_id": actual.get("workflow_id"),
        "output_node_id": actual.get("output_node_id"),
        "metadata": metadata,
        "bindings": bound_fields,
        "workflow": graph,
        "workflow_url": base + "workflow.json" if graph else None,
        "submission": read_json(folder / "submission.json"),
    }
    if actual.get("backend_kind") == "tela":
        detail.pop("comfyui", None)
        detail["tela"] = {
            "instance_name": actual.get("backend_name"),
            "model": actual.get("upstream_model"),
            "job_id": task.get("upstream_job_id"),
            "options": actual.get("tela_options"),
            "state": task.get("submission_state"),
        }
    detail["downloads"] = [
        {"name": name, "url": base + name}
        for name in (
            "workflow.json",
            "workflow_metadata.json",
            "context_ir.json",
            "ir_trace.json",
            "submission.json",
            "understanding/manifest.json",
        )
        if (folder / name).is_file()
    ]
    task["outputs"] = task_outputs(task_id, task)


def _media_sources(original: dict, actual: dict, kind: str) -> tuple[list, list]:
    field = kind + "s"
    sources = original.get(field) or []
    if kind == "image" and (
        original.get("firstFrame") is not None or original.get("lastFrame") is not None
    ):
        sources = [
            item
            for item in (original.get("firstFrame"), original.get("lastFrame"))
            if item is not None
        ]
    stored = actual.get(field) or []
    return sources, stored


def _media_role(kind: str, actual: dict, index: int) -> str:
    role = "reference"
    if kind == "image" and actual.get("mode") == "image":
        role = (
            "last_frame"
            if actual.get("keyframe_role") == "last" or index == 1
            else "first_frame"
        )
    return role


def _media_preview(
    raw, stored: list, index: int, kind: str, actual: dict, task_id: str | None
) -> dict:
    item = raw if isinstance(raw, dict) else {"url": raw}
    ref = (
        stored[index] if index < len(stored) and isinstance(stored[index], dict) else {}
    )
    role = _media_role(kind, actual, index)
    preview = None
    if task_id and ref.get("path"):
        preview = f"/admin/tasks/{task_id}/files/" + quote(ref["path"], safe="/")
    return {
        "id": f"{kind}-{index + 1}",
        "kind": kind,
        "index": index + 1,
        "role": role,
        "name": item.get("name") or ref.get("name") or f"{kind}-{index + 1}",
        "mime_type": item.get("mimeType") or ref.get("mime_type"),
        "url": preview,
        "source": safe_json(item),
    }


def enrich_detail(detail: dict[str, Any], data_dir: Path) -> dict[str, Any]:
    task = detail.get("task") or {}
    task_id = detail.get("task_id")
    original = detail.get("input") or {}
    actual = task.get("request") or detail.get("normalized") or {}
    if task_id:
        _task_artifacts(detail, task, task_id, data_dir, actual)
    media = []
    for kind in ("image", "video", "audio"):
        sources, stored = _media_sources(original, actual, kind)
        for index, raw in enumerate(sources or stored):
            media.append(_media_preview(raw, stored, index, kind, actual, task_id))
    detail["media"] = media
    detail["final_fields"] = {
        key: actual.get(key)
        for key in (
            "model",
            "base_model_id",
            "ir_provider_id",
            "n",
            "output_format",
            "negative_prompt",
            "workflow_id",
            "prompt",
            "generation_mode",
            "mode",
            "keyframe_role",
            "seconds",
            "ratio",
            "requested_ratio",
            "auto_ratio_source",
            "resolution",
            "width",
            "height",
            "seed",
            "generate_audio",
            "refresh_media_understanding",
            "retry_count",
            "referenceOrder",
            "sampling_profile",
            "ref_image_size",
            "other",
        )
        if key in actual
    }
    return safe_json(detail)

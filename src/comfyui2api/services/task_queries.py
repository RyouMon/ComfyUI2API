"""The production v1 contract shared by image and video clients."""

from __future__ import annotations

import copy
from urllib.parse import quote

from comfyui2api.core.audit import read_json, safe_json, task_outputs
from comfyui2api.generation.manager import (
    TERMINAL_STATUSES,
    reported_progress,
)


def task_view(row):
    request = row["request"]
    stage_map = {
        "uploading": "preparing_inputs",
        "building_workflow": "preparing_workflow",
        "submitting": "waiting_for_backend",
        "polling": "generating",
        "downloading": "saving_outputs",
        "recovered": "waiting_for_backend",
    }
    stage = (
        "finished"
        if row["status"] in TERMINAL_STATUSES
        else stage_map.get(row.get("stage"), row.get("stage") or "queued")
    )
    outputs = task_outputs(row["id"], row)
    cancellation = _cancellation(row)
    return {
        "id": row["id"],
        "object": "generation.task",
        "type": row["object"],
        "model": row["model"],
        "status": "running" if row["status"] == "in_progress" else row["status"],
        "stage": stage,
        "progress": reported_progress(row),
        "version": row.get("version", 1),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row.get("started_at"),
        "finished_at": row.get("completed_at"),
        "outputs": outputs,
        "error": {
            "code": row["error_code"] or "GENERATION_FAILED",
            "message": row["error_message"] or "生成失败",
            "retryable": row.get("error_code") not in {"MEDIA_DURATION_LIMIT", "UPSTREAM_SUBMISSION_UNKNOWN"}
            and row.get("submission_state") not in {"sending", "unknown"},
        }
        if row["status"] == "failed"
        else None,
        "cancellation": cancellation,
        "metadata": request.get("metadata", {}),
    }


def _cancellation(row):
    cancellation = None
    if row.get("cancel_requested_at"):
        remote = (row.get("cancellation") or {}).get("upstream") or (row.get("cancellation") or {}).get("comfyui") or {}
        cancellation = {
            "requested_at": row["cancel_requested_at"],
            "reason": row.get("cancel_reason"),
            "status": "confirmed"
            if row["status"] == "cancelled"
            else "failed"
            if remote.get("state") == "error"
            else "pending",
        }
        if remote.get("state") == "error":
            cancellation["error"] = {
                "code": remote.get("code", "CANCEL_FAILED"),
                "message": remote.get("message", "取消失败"),
                "retryable": True,
            }
    return cancellation


def input_assets(row):
    assets = []
    original = row["request"].get("original_request") or {}
    content = original.get("content", [])
    for field, kind in (("images", "image"), ("videos", "video"), ("audios", "audio")):
        typed = [
            (i, c) for i, c in enumerate(content) if c.get("type") == kind + "_url"
        ]
        for index, entry in enumerate(row["request"].get(field) or [], 1):
            if entry.get("type") != "file":
                continue
            aid = kind + "-" + str(index)
            roles = row["request"].get("input_roles", {}).get(kind, [])
            role_info = _role_info(roles, typed, index, kind)
            role = role_info["role"]
            assets.append(
                {
                    "id": aid,
                    "type": kind,
                    "name": entry.get("name"),
                    "role": role,
                    "content_index": role_info["content_index"],
                    "reference_index": index,
                    "url": f"/v1/tasks/{row['id']}/inputs/{aid}",
                    "mime_type": entry.get("mime_type", "application/octet-stream"),
                }
            )
    return assets


def _role_info(roles, typed, index, kind):
    if len(roles) >= index:
        return roles[index - 1]
    if len(typed) >= index:
        position, item = typed[index - 1]
        return {"role": item["role"], "content_index": position}
    return {"role": "reference_" + kind, "content_index": None}


def observation_view(report: dict) -> list[dict]:
    observations = []
    for item in report.get("assets", report.get("items", [])):
        observations.append(_observation(item))
    if (
        report.get("status") == "failed"
        and report.get("current_asset")
        and not any(o["input_id"] == report["current_asset"] for o in observations)
    ):
        observations.append(
            {
                "input_id": report["current_asset"],
                "status": "failed",
                "summary": None,
                "limitations": [str(report.get("error") or "素材理解失败")],
            }
        )
    return observations


def _observation(item):
    visual = item.get("visual") or {}
    pages = item.get("visual_pages") or []
    summary = (
        item.get("summary")
        or visual.get("description")
        or "\n".join(p.get("description", "") for p in pages if p.get("description"))
        or None
    )
    status = item.get("status")
    cache = item.get("cache") if isinstance(item.get("cache"), dict) else None
    return {
        "input_id": str(
            item.get("id")
            or item.get("type", "image") + "-" + str(item.get("index", 1))
        ),
        "status": "completed"
        if status in ("complete", "completed")
        else "skipped"
        if status == "skipped"
        else "failed",
        "summary": summary,
        "limitations": _limitations(item, visual, pages),
        "cached": cache.get("hit") if cache is not None else None,
    }


def _limitations(item, visual, pages):
    limitations = item.get("limitations") or []
    if isinstance(limitations, str):
        limitations = [limitations]
    limitations = list(limitations) + list(visual.get("uncertainties") or [])
    for page in pages:
        limitations.extend(page.get("uncertainties") or [])
    if item.get("sampling", {}).get("sampled_not_every_frame"):
        limitations.append("视频观察来自覆盖首尾的抽帧网格，不代表逐帧理解。")
    audio_note = (item.get("audio") or {}).get("limitations")
    if audio_note:
        limitations.append(audio_note)
    return limitations


def _detail_original_request(base_url: str, row: dict) -> dict:
    """Expose persisted file references as valid, authenticated API URLs.

    Task rows deliberately store only relative paths. ``TaskDetails`` keeps the
    original request schema for clients, whose source models require absolute
    HTTP(S) URLs, so translate the internal references at the response boundary.
    """
    original = copy.deepcopy(row["request"].get("original_request") or {})
    if not isinstance(original, dict):
        return {}
    base = base_url.rstrip("/")
    path_urls: dict[str, str] = {}
    for asset in input_assets(row):
        field = asset["type"] + "s"
        entries = row["request"].get(field) or []
        index = asset["reference_index"] - 1
        if (
            index < len(entries)
            and isinstance(entries[index], dict)
            and entries[index].get("path")
        ):
            path_urls[str(entries[index]["path"])] = base + asset["url"]

    def replace(value):
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            if value.get("type") == "file" and value.get("path"):
                path = str(value["path"])
                url = (
                    path_urls.get(path)
                    or f"{base}/admin/tasks/{row['id']}/files/{quote(path, safe='/')}"
                )
                result = {"url": url}
                if value.get("name"):
                    result["name"] = value["name"]
                return result
            return {key: replace(item) for key, item in value.items()}
        return value

    return replace(original)


def task_details(row, settings, events, base_url):
    task_id = row["id"]
    req = row["request"]
    folder = settings.task_dir(task_id)
    ir = read_json(folder / "context_ir.json") or {}
    original = _detail_original_request(base_url, row)
    if not original:
        original = {
            "model": row["model"],
            "content": [{"type": "text", "text": row["prompt"]}],
            "duration": int(row["seconds"]),
        }
    norm = {
        k: req.get(k)
        for k in (
            "model",
            "prompt",
            "negative_prompt",
            "workflow_id",
            "seed",
            "width",
            "height",
            "ratio",
            "resolution",
            "sampling_profile",
            "ref_image_size",
            "generate_audio",
            "n",
            "output_format",
        )
    }
    norm.update(
        type=row["object"],
        mode=req.get("generation_mode", req.get("mode", "text")),
        duration=int(req.get("seconds", 0)) if row["object"] == "video" else None,
        parameters=req.get("parameters", {}),
    )
    stages = _steps(row, folder, events, ir)
    return {
        "task": task_view(row),
        "original_request": original,
        "inputs": input_assets(row),
        "normalized_request": norm,
        "context_ir": _ir_details(row, folder, ir, original),
        "steps": stages,
    }


def _steps(row, folder, events, ir):
    req = row["request"]
    stages = []
    for event in events:
        stages.append(
            {
                "stage": event["stage"] or "queued",
                "status": "failed" if event["status"] == "failed" else "completed",
                "started_at": event["at"],
                "output": {"status": event["status"], "progress": event["progress"]},
            }
        )
    trace = read_json(folder / "ir_trace.json") or {}
    if trace:
        stages.append(
            {
                "stage": "writing_prompt",
                "status": trace["status"]
                if trace.get("status") in ("completed", "failed")
                else "running",
                "input": {
                    "guide_id": (req.get("profile_config") or {}).get("guide_id"),
                    "skills": safe_json(trace.get("skills", [])),
                    "provider_model": trace.get("provider_model"),
                },
                "output": {
                    "revised_prompt": ir.get("prompt"),
                    "llm": trace.get("llm", {}),
                },
                "started_at": trace.get("started_at"),
                "finished_at": trace.get("completed_at"),
                "error": {
                    "code": trace.get("error_code", "IR_PROTOCOL"),
                    "message": trace["error"],
                }
                if trace.get("error")
                else None,
            }
        )
    stages.append(_execution_step(row, folder))
    return stages


def _execution_step(row, folder):
    if row["request"].get("backend_kind") == "tela":
        return {
            "stage": "preparing_workflow",
            "status": "completed" if row.get("submission_state") else "pending",
            "output": {"backend": "tela", "workflow_id": row["request"]["workflow_id"],
                       "submission": row.get("submission_state")},
        }
    return {
        "stage": "preparing_workflow",
        "status": "completed" if row.get("comfy_prompt_id") else "pending",
        "output": {
            "prompt_id": row.get("comfy_prompt_id"),
            "bindings": safe_json((read_json(folder / "workflow_metadata.json") or {}).get("bindings", [])),
        },
    }


def _ir_details(row, folder, ir, original):
    req = row["request"]
    enabled = req.get("context_ir_enabled", False)
    report = (
        ir.get("media_understanding")
        or req.get("media_understanding")
        or read_json(folder / "understanding" / "manifest.json")
        or {}
    )
    observations = observation_view(report)
    return {
        "enabled": enabled,
        "status": _ir_status(row, enabled),
        "original_prompt": original.get("prompt")
        or next(
            (c["text"] for c in original.get("content", []) if c.get("type") == "text"),
            "",
        ),
        "revised_prompt": ir.get("prompt"),
        "selected_workflow_id": ir.get("workflow_id"),
        "media_observations": observations,
        "reference_plan": ir.get("references", []),
        "notes": ir.get("notes"),
    }


def _ir_status(row, enabled):
    if not enabled:
        return "disabled"
    if row["request"].get("context_ir_completed"):
        return "completed"
    return {"failed": "failed", "queued": "pending"}.get(row["status"], "running")

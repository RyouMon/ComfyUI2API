"""Built-in Model Context Protocol (MCP) server for ComfyUI2API.

Exposes Streamable HTTP at ``/mcp`` (MCP 2025-03-26 / 2025-06-18 / 2025-11-25)
and legacy HTTP+SSE compatibility at ``/mcp/sse`` + ``/mcp/messages``
(MCP 2024-11-05), sharing the gateway's long-lived API-key / session auth,
durable TaskManager, Context IR pipeline, and audit log store.
"""

from __future__ import annotations

import asyncio
import base64
from collections import OrderedDict
import json
from pathlib import Path
import re
import subprocess
import time
import uuid
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from PIL import Image
from pydantic import ValidationError

from comfyui2api_contract.models import (
    ImageGenerationRequest,
    VideoGenerationRequest,
)

from .audit import read_json, safe_json
from .auth import require_auth
from .comfy import ComfyUIError
from .instances import check_health as check_instance_health
from .model_variants import resolve_model, variants
from .workflows.model_catalog import public_model
from .public_api import (
    _GATEWAY_LOCAL_MEDIA_PATH_RE,
    _detail_original_request,
    _gateway_origins,
    _origin_key,
    accept,
    input_assets,
    observation_view,
    task_view,
)
from .tasks import TERMINAL_STATUSES, TaskStateError
from .thumbnails import output_thumbnail

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
SERVER_VERSION = "1.0.0"
MAX_INLINE_FULL_IMAGE_BYTES = 10 * 1024 * 1024
MAX_SESSIONS = 512
SSE_KEEPALIVE_SECONDS = 12.0

ProgressCallback = Callable[[float, float, str], Awaitable[None]]

mcp_router = APIRouter(include_in_schema=False)


class _SessionRegistry:
    """Bounded registry for Streamable HTTP and legacy SSE MCP sessions.

    All durable generation state lives in SQLite via ``TaskManager``, so
    unknown non-deleted Streamable HTTP session IDs are transparently adopted
    across container restarts while explicitly ``DELETE``d session IDs return
    HTTP 404 as required by the MCP Streamable HTTP specification.
    """

    def __init__(self, max_sessions: int = MAX_SESSIONS) -> None:
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._deleted: OrderedDict[str, float] = OrderedDict()
        self._sse_queues: dict[str, asyncio.Queue[dict[str, Any] | None]] = {}

    def create(self, protocol_version: str) -> str:
        session_id = uuid.uuid4().hex
        self._put(session_id, protocol_version)
        return session_id

    def _put(self, session_id: str, protocol_version: str) -> dict[str, Any]:
        self._deleted.pop(session_id, None)
        state = {
            "id": session_id,
            "protocol_version": protocol_version,
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        self._sessions[session_id] = state
        self._sessions.move_to_end(session_id)
        while len(self._sessions) > self._max_sessions:
            self._sessions.popitem(last=False)
        return state

    def is_deleted(self, session_id: str) -> bool:
        return session_id in self._deleted

    def touch_or_adopt(self, session_id: str | None, fallback_version: str = DEFAULT_PROTOCOL_VERSION) -> dict[str, Any] | None:
        if not session_id:
            return None
        if session_id in self._deleted:
            return None
        existing = self._sessions.get(session_id)
        if existing is not None:
            existing["updated_at"] = time.time()
            self._sessions.move_to_end(session_id)
            return existing
        return self._put(session_id, fallback_version)

    def delete(self, session_id: str) -> bool:
        existed = self._sessions.pop(session_id, None) is not None
        queue = self._sse_queues.pop(session_id, None)
        if queue is not None:
            queue.put_nowait(None)
            existed = True
        self._deleted[session_id] = time.time()
        while len(self._deleted) > self._max_sessions:
            self._deleted.popitem(last=False)
        return existed

    def open_sse(self) -> tuple[str, asyncio.Queue[dict[str, Any] | None]]:
        session_id = self.create( "2024-11-05")
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._sse_queues[session_id] = queue
        return session_id, queue

    def get_sse(self, session_id: str) -> asyncio.Queue[dict[str, Any] | None] | None:
        return self._sse_queues.get(session_id)

    def close_sse(self, session_id: str) -> None:
        self._sse_queues.pop(session_id, None)
        self._sessions.pop(session_id, None)


def _registry(request: Request) -> _SessionRegistry:
    reg = getattr(request.app.state, "mcp_sessions", None)
    if reg is None:
        reg = _SessionRegistry()
        request.app.state.mcp_sessions = reg
    return reg


def _external_origin(request: Request) -> str:
    origins = _gateway_origins(request)
    return origins[-1].rstrip("/")


def _internal_origin(request: Request) -> str:
    origins = _gateway_origins(request)
    return origins[0].rstrip("/")


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _normalize_media_source(value: Any, request: Request) -> dict[str, Any]:
    """Accept string URL/data-URI/relative-gateway-path or {url, name?} object."""
    if isinstance(value, str):
        raw_url = value.strip()
        name = None
    elif isinstance(value, dict):
        raw_url = str(value.get("url") or "").strip()
        raw_name = value.get("name")
        name = str(raw_name).strip() if isinstance(raw_name, str) and raw_name.strip() else None
    else:
        raise ValueError("媒体输入必须是 URL/Data URI 字符串或包含 url 字段的对象")

    if not raw_url:
        raise ValueError("媒体 url 不能为空")

    internal = _internal_origin(request)
    if raw_url.startswith("/"):
        parsed_rel = urlparse(raw_url)
        if _GATEWAY_LOCAL_MEDIA_PATH_RE.fullmatch(parsed_rel.path):
            raw_url = f"{internal}{parsed_rel.path}"
    elif raw_url.startswith(("http://", "https://")):
        origin_keys = {k for o in _gateway_origins(request) if (k := _origin_key(o)) is not None}
        key = _origin_key(raw_url)
        parsed_abs = urlparse(raw_url)
        if key is not None and key in origin_keys and _GATEWAY_LOCAL_MEDIA_PATH_RE.fullmatch(parsed_abs.path):
            raw_url = f"{internal}{parsed_abs.path}"

    result: dict[str, Any] = {"url": raw_url}
    if name:
        result["name"] = name
    return result


def _enrich_task(request: Request, task: dict[str, Any]) -> dict[str, Any]:
    origin = _external_origin(request)
    enriched = dict(task)
    outputs = []
    for item in task.get("outputs") or []:
        out = dict(item)
        rel_url = str(out.get("url") or "")
        if rel_url.startswith("/"):
            out["full_url"] = f"{origin}{rel_url}"
            out["download_url"] = f"{origin}{rel_url}?download=true"
            if out.get("type") in {"image", "video"}:
                out["thumbnail_url"] = f"{origin}{rel_url}?thumbnail=true"
        outputs.append(out)
    enriched["outputs"] = outputs
    enriched["task_url"] = f"{origin}/v1/tasks/{task['id']}"
    enriched["details_url"] = f"{origin}/v1/tasks/{task['id']}/details"
    return enriched


def _output_file_path(request: Request, row: dict[str, Any], output_id: str) -> tuple[Path, dict[str, Any]] | None:
    settings = request.app.state.settings
    task_id = row["id"]
    asset = next((a for a in (row.get("output") or {}).get("assets", []) if a.get("id") == output_id), None)
    if asset and asset.get("path"):
        folder = settings.task_dir(task_id)
        path = (folder / str(asset["path"])).resolve()
        if _inside(path, folder) and path.is_file():
            return path, asset
    if row.get("video_path") and output_id == "output-1":
        path = Path(str(row["video_path"]))
        if not path.is_absolute():
            path = settings.data_dir / path
        path = path.resolve()
        if _inside(path, settings.data_dir) and path.is_file():
            return path, {"id": "output-1", "type": "video", "mime_type": "video/mp4", "filename": f"{task_id}.mp4"}
    return None


async def _collect_previews(
    request: Request,
    row: dict[str, Any],
    mode: str,
) -> tuple[list[dict[str, str]], list[str]]:
    """Build optional MCP ImageContent blocks for completed image/video outputs."""
    if mode == "none" or row.get("status") != "completed":
        return [], []
    if mode not in {"thumbnail", "full"}:
        raise ValueError("include_preview 仅支持 none、thumbnail 或 full")

    view = task_view(row)
    outputs = view.get("outputs") or []
    primaries = [o for o in outputs if o.get("role") == "primary"] or outputs
    blocks: list[dict[str, str]] = []
    warnings: list[str] = []

    for out in primaries:
        resolved = _output_file_path(request, row, str(out["id"]))
        if resolved is None:
            continue
        path, asset = resolved
        kind = str(asset.get("type") or out.get("type") or "")
        if kind not in {"image", "video"}:
            continue

        if mode == "full" and kind == "image":
            try:
                size = path.stat().st_size
                if size <= MAX_INLINE_FULL_IMAGE_BYTES:
                    raw = await asyncio.to_thread(path.read_bytes)
                    blocks.append(
                        {
                            "type": "image",
                            "data": base64.b64encode(raw).decode("ascii"),
                            "mimeType": str(asset.get("mime_type") or out.get("mime_type") or "image/png"),
                        }
                    )
                    continue
                warnings.append(f"{out['id']} 体积超过 10 MiB，已自动降级为缩略图预览")
            except OSError:
                warnings.append(f"{out['id']} 原图读取失败")
                continue

        try:
            async with request.app.state.thumbnail_slots:
                thumb = await asyncio.to_thread(output_thumbnail, path, kind)
            blocks.append(
                {
                    "type": "image",
                    "data": base64.b64encode(thumb).decode("ascii"),
                    "mimeType": "image/jpeg",
                }
            )
        except (OSError, ValueError, subprocess.SubprocessError, Image.DecompressionBombError):
            warnings.append(f"{out['id']} 无法生成缩略图预览")

    return blocks, warnings


async def _wait_for_terminal(
    request: Request,
    task_id: str,
    timeout_seconds: float,
    on_progress: ProgressCallback | None = None,
) -> tuple[dict[str, Any], bool]:
    """Wait until a task reaches a terminal status or timeout_seconds elapses.

    Timeout or client disconnect never cancels the background ComfyUI task.
    """
    settings = request.app.state.settings
    manager = request.app.state.manager
    interval = max(0.01, min(float(settings.event_poll_seconds), float(settings.poll_seconds)))
    deadline = time.monotonic() + max(0.1, float(timeout_seconds))
    last_marker: tuple[Any, ...] | None = None

    while True:
        row = manager.get(task_id)
        if row is None or row.get("deleted"):
            raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND", "message": "任务不存在或已删除"})
        view = task_view(row)
        marker = (view["status"], view["stage"], view.get("progress"))
        if on_progress is not None and marker != last_marker:
            last_marker = marker
            pct = float(view["progress"]) if view.get("progress") is not None else (100.0 if view["status"] == "completed" else 0.0)
            await on_progress(pct, 100.0, f"{task_id}: {view['status']} ({view['stage']})")
        if row["status"] in TERMINAL_STATUSES:
            return row, False
        remaining = deadline - time.monotonic()
        if remaining <= 0 or getattr(manager, "_stopping", False):
            return row, True
        await asyncio.sleep(min(interval, remaining))


def _compact_model(descriptor: dict[str, Any]) -> dict[str, Any]:
    caps = descriptor.get("capabilities") or {}
    summary: dict[str, Any] = {
        "id": descriptor["id"],
        "base_model_id": descriptor.get("base_model_id"),
        "name": descriptor["name"],
        "type": descriptor["type"],
        "description": descriptor.get("description", ""),
        "context_ir": descriptor.get("context_ir"),
        "modes": caps.get("modes", []),
        "ratios": caps.get("ratios", []),
        "resolutions": caps.get("resolutions", []),
        "defaults": caps.get("defaults", {}),
        "workflows": [w["id"] for w in descriptor.get("workflows") or []],
    }
    if descriptor["type"] == "image":
        summary["max_images"] = caps.get("max_images", 0)
        summary["max_n"] = (caps.get("n") or {}).get("max", 1)
        summary["negative_prompt"] = caps.get("negative_prompt", False)
        summary["mask"] = caps.get("mask", False)
        summary["output_formats"] = caps.get("output_formats", [])
    else:
        summary["duration"] = caps.get("duration")
        summary["max_reference_images"] = caps.get("max_reference_images", 0)
        summary["max_reference_videos"] = caps.get("max_reference_videos", 0)
        summary["max_reference_audios"] = caps.get("max_reference_audios", 0)
        summary["sampling_profiles"] = caps.get("sampling_profiles", [])
        summary["audio"] = caps.get("audio")
    params_props = (descriptor.get("parameters_schema") or {}).get("properties") or {}
    if params_props:
        summary["parameter_keys"] = sorted(params_props.keys())
    return summary


def _build_task_details_payload(request: Request, row: dict[str, Any]) -> dict[str, Any]:
    task_id = row["id"]
    req = row["request"]
    folder = request.app.state.settings.task_dir(task_id)
    ir = read_json(folder / "context_ir.json") or {}
    original = _detail_original_request(request, row)
    if not original:
        original = {"model": row["model"], "content": [{"type": "text", "text": row["prompt"]}], "duration": int(row["seconds"])}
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
    enabled = req.get("context_ir_enabled", False)
    report = ir.get("media_understanding") or req.get("media_understanding") or read_json(folder / "understanding" / "manifest.json") or {}
    observations = observation_view(report)
    stages = []
    for event in request.app.state.manager.store.events(task_id):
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
                "status": "completed" if trace.get("status") == "completed" else "failed" if trace.get("status") == "failed" else "running",
                "input": {
                    "guide_id": (req.get("profile_config") or {}).get("guide_id"),
                    "skills": safe_json(trace.get("skills", [])),
                    "provider_model": trace.get("provider_model"),
                },
                "output": {"revised_prompt": ir.get("prompt"), "llm": trace.get("llm", {})},
                "started_at": trace.get("started_at"),
                "finished_at": trace.get("completed_at"),
                "error": {"code": trace.get("error_code", "IR_PROTOCOL"), "message": trace["error"]} if trace.get("error") else None,
            }
        )
    stages.append(
        {
            "stage": "preparing_workflow",
            "status": "completed" if row.get("comfy_prompt_id") else "pending",
            "output": {
                "prompt_id": row.get("comfy_prompt_id"),
                "bindings": safe_json((read_json(folder / "workflow_metadata.json") or {}).get("bindings", [])),
            },
        }
    )
    origin = _external_origin(request)
    inputs = []
    for asset in input_assets(row):
        item = dict(asset)
        if str(item.get("url") or "").startswith("/"):
            item["full_url"] = f"{origin}{item['url']}"
        inputs.append(item)
    return {
        "task": _enrich_task(request, task_view(row)),
        "original_request": original,
        "inputs": inputs,
        "normalized_request": norm,
        "context_ir": {
            "enabled": enabled,
            "status": "disabled"
            if not enabled
            else "completed"
            if req.get("context_ir_completed")
            else "failed"
            if row["status"] == "failed"
            else "pending"
            if row["status"] == "queued"
            else "running",
            "original_prompt": original.get("prompt") or next((c["text"] for c in original.get("content", []) if c.get("type") == "text"), ""),
            "revised_prompt": ir.get("prompt"),
            "selected_workflow_id": ir.get("workflow_id"),
            "media_observations": observations,
            "reference_plan": ir.get("references", []),
            "notes": ir.get("notes"),
        },
        "steps": stages,
    }


_MEDIA_REF_SCHEMA: dict[str, Any] = {
    "oneOf": [
        {
            "type": "string",
            "description": "HTTP(S) URL、完整 data:...;base64,... Data URI，或本网关产物/素材相对路径（如 /v1/tasks/tsk_xxx/outputs/output-1）。",
        },
        {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "HTTP(S) URL、Data URI 或本网关相对路径。"},
                "name": {"type": "string", "description": "可选素材名称，便于 Context IR 识别引用。"},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    ]
}

MCP_INSTRUCTIONS = (
    "ComfyUI2API 是统一的图像与视频创意生成网关。"
    "首次生成前请先调用 list_models（必要时调用 get_model）查看当前已启用模型 ID、支持模式、比例、分辨率与默认参数。"
    "图片生成使用 generate_image，视频生成/超分使用 generate_video；两者默认 wait=true 等待生成完成并返回产物 URL 与缩略图预览，"
    "也可设 wait=false 异步提交后用 get_task / wait_for_task 追踪。参考素材可直接复用前序任务的产物 URL 或相对路径（如 /v1/tasks/.../outputs/output-1），"
    "网关会自动从本地存储直读而无需二次上传。等待超时或客户端断开不会取消后台生成任务，取消请显式调用 cancel_task。"
)

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "check_health",
        "title": "检查网关与 ComfyUI 健康状态",
        "description": "检查 ComfyUI2API 网关与已启用 ComfyUI 后端实例的连通性、队列排队数、系统信息与 GPU 显存状态。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_instances": {
                    "type": "boolean",
                    "default": True,
                    "description": "是否逐个探测管理台中已启用的 ComfyUI 实例状态与队列。",
                }
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "检查网关与 ComfyUI 健康状态",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "list_models",
        "title": "列出可用图片与视频模型",
        "description": "列出当前已启用的图片（image）与视频（video）生成模型，包含可用 model ID、支持模式、比例、分辨率、默认参数与 Context IR 配置。提交生成前应先查询此列表。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "type": {
                    "type": "string",
                    "enum": ["image", "video"],
                    "description": "可选按媒体类型过滤：image 或 video；省略返回全部已启用模型。",
                },
                "compact": {
                    "type": "boolean",
                    "default": True,
                    "description": "默认 true 返回精简参数摘要；传 false 返回完整能力描述与 parameters_schema。",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "列出可用图片与视频模型",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_model",
        "title": "查看模型详细能力",
        "description": "获取单个模型（model_id）的完整能力规范，包括分辨率档位、自定义宽高范围与对齐步长、时长或输出张数范围、采样方案、可用工作流与扩展参数 JSON Schema。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "model_id": {
                    "type": "string",
                    "description": "来自 list_models 的模型 ID。",
                }
            },
            "required": ["model_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "查看模型详细能力",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "generate_image",
        "title": "创建图片生成任务",
        "description": "提交文生图、参考图生图或局部重绘（inpaint）任务。支持 Context IR 自动提示词编排。默认 wait=true 等待完成并返回产物 URL 与轻量缩略图预览；超时不会取消后台任务。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {"type": "string", "description": "已启用的图片模型 ID（来自 list_models）。"},
                "prompt": {"type": "string", "description": "创作提示词或自然语言描述。"},
                "negative_prompt": {"type": "string", "description": "可选反向提示词（仅声明支持的模型可用）。"},
                "images": {
                    "type": "array",
                    "items": _MEDIA_REF_SCHEMA,
                    "description": "可选有序参考图片列表（HTTP(S) URL、Data URI 或本网关 /v1/tasks/... 产物路径）。",
                },
                "mask": {
                    **_MEDIA_REF_SCHEMA,
                    "description": "可选局部重绘蒙版（仅支持 inpaint 的模型可用，且 images 必须恰好 1 张；白色重绘、黑色保留）。",
                },
                "ratio": {"type": "string", "description": "画面比例（如 auto、1:1、16:9、9:16、4:3、3:4 等，与自定义宽高互斥）。"},
                "resolution": {"type": "string", "description": "分辨率档位（如 0.25MP、1MP、2MP、4MP 或 custom）。"},
                "width": {"type": "integer", "minimum": 1, "description": "自定义像素宽（必须与 height 同传且设 resolution='custom'、不传 ratio）。"},
                "height": {"type": "integer", "minimum": 1, "description": "自定义像素高。"},
                "n": {"type": "integer", "minimum": 1, "default": 1, "description": "期望生成的图片张数。"},
                "output_format": {"type": "string", "enum": ["png", "jpeg", "webp"], "description": "输出图片格式。"},
                "seed": {"type": "integer", "minimum": 0, "maximum": 9007199254740991, "description": "可选随机种子。"},
                "context_ir": {"type": "boolean", "description": "是否启用 Context IR 提示词改写；省略按模型默认，传 false 直通工作流。"},
                "refresh_media_understanding": {"type": "boolean", "description": "是否忽略缓存强制重新理解参考图片。"},
                "workflow_id": {"type": "string", "description": "可选显式指定模型下的工作流 ID。"},
                "parameters": {"type": "object", "description": "模型声明的扩展参数对象。"},
                "metadata": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "客户端关联元数据（如 session_id、client_id）。",
                },
                "idempotency_key": {"type": "string", "description": "可选幂等键（1-200 字符）；省略时自动生成唯一键。"},
                "wait": {"type": "boolean", "default": True, "description": "是否在本次调用中等待生成完成（默认 true；false 则立即返回 task_id）。"},
                "wait_timeout_seconds": {"type": "number", "minimum": 1, "maximum": 3600, "default": 300, "description": "wait=true 时的最长等待秒数。"},
                "include_preview": {
                    "type": "string",
                    "enum": ["none", "thumbnail", "full"],
                    "default": "thumbnail",
                    "description": "完成时是否附带 MCP ImageContent 内联图像：thumbnail（默认 160px JPEG 缩略图）、full（原图，<=10MiB）或 none。",
                },
            },
            "required": ["model", "prompt"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "创建图片生成任务",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "generate_video",
        "title": "创建视频生成或超分任务",
        "description": (
            "提交视频生成或视频 2K 超分任务。可直接通过 prompt + first_frame / last_frame / reference_images / reference_videos / reference_audios "
            "便捷传参，也可直接传完整 content 数组以精确控制多素材交错顺序。默认 wait=true 等待完成并返回视频 URL 与首帧缩略图预览。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {"type": "string", "description": "已启用的视频生成或视频超分模型 ID（来自 list_models）。"},
                "prompt": {"type": "string", "description": "创作提示词或自然语言意图（未传 content 时必填）。"},
                "first_frame": {**_MEDIA_REF_SCHEMA, "description": "首帧图片（不能与 reference_* 混用；可直接传前序 generate_image 产物路径）。"},
                "last_frame": {**_MEDIA_REF_SCHEMA, "description": "尾帧图片（可单独使用或与 first_frame 组成首尾帧生成）。"},
                "reference_images": {"type": "array", "items": _MEDIA_REF_SCHEMA, "description": "全能参考模式下的参考图片列表。"},
                "reference_videos": {"type": "array", "items": _MEDIA_REF_SCHEMA, "description": "全能参考或视频超分模式下的参考/输入视频列表。"},
                "reference_audios": {"type": "array", "items": _MEDIA_REF_SCHEMA, "description": "全能参考模式下的参考音频列表（需至少配合一张参考图或一个参考视频）。"},
                "content": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "高级用法：直接传与 POST /v1/videos/generations 一致的有序 content 数组；提供此项时忽略便捷素材字段。",
                },
                "mode": {
                    "type": "string",
                    "enum": ["text", "first_frame", "last_frame", "first_last_frame", "reference"],
                    "description": "可选显式生成模式；省略时根据所传素材自动推断。",
                },
                "duration": {"type": "integer", "minimum": 1, "description": "视频整数时长（秒），省略使用模型默认值。"},
                "ratio": {"type": "string", "description": "画面比例（如 auto、16:9、9:16、1:1 等）。"},
                "resolution": {"type": "string", "description": "分辨率档位（如 720P、1080P、2K 或 custom）。"},
                "width": {"type": "integer", "minimum": 1, "description": "自定义像素宽（需与 height 同传且 resolution='custom'）。"},
                "height": {"type": "integer", "minimum": 1, "description": "自定义像素高。"},
                "generate_audio": {"type": "boolean", "description": "是否输出音频（仅支持音频开关的工作流可设为 false）。"},
                "sampling_profile": {"type": "string", "description": "采样方案（如 h3-larry6、h3-native25）。"},
                "ref_image_size": {
                    "type": "string",
                    "enum": ["match", "1k", "1.5k", "2k", "original"],
                    "description": "参考图预处理尺寸档位。",
                },
                "seed": {"type": "integer", "minimum": 0, "maximum": 9007199254740991, "description": "可选随机种子。"},
                "context_ir": {"type": "boolean", "description": "是否启用 Context IR；传 false 直通工作流。"},
                "refresh_media_understanding": {"type": "boolean", "description": "是否忽略缓存强制重新理解参考素材。"},
                "workflow_id": {"type": "string", "description": "可选显式指定工作流 ID。"},
                "parameters": {"type": "object", "description": "模型声明的扩展参数对象。"},
                "metadata": {"type": "object", "additionalProperties": {"type": "string"}, "description": "客户端关联元数据。"},
                "idempotency_key": {"type": "string", "description": "可选幂等键（1-200 字符）；省略时自动生成唯一键。"},
                "wait": {"type": "boolean", "default": True, "description": "是否等待视频生成完成（默认 true；false 则立即返回 task_id）。"},
                "wait_timeout_seconds": {"type": "number", "minimum": 1, "maximum": 3600, "default": 600, "description": "wait=true 时的最长等待秒数（默认 600 秒）。"},
                "include_preview": {
                    "type": "string",
                    "enum": ["none", "thumbnail"],
                    "default": "thumbnail",
                    "description": "完成时是否附带视频首帧 JPEG 缩略图 ImageContent 预览（默认 thumbnail）。",
                },
            },
            "required": ["model"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "创建视频生成或超分任务",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_task",
        "title": "查询任务状态与产物",
        "description": "查询单个生成任务的当前状态、阶段、进度百分比、错误信息与产物 URL，可选附带产物图像预览。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "任务 ID（如 tsk_...）。"},
                "include_preview": {
                    "type": "string",
                    "enum": ["none", "thumbnail", "full"],
                    "default": "none",
                    "description": "若任务已完成，是否附带产物 ImageContent 预览（默认 none）。",
                },
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "查询任务状态与产物",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "wait_for_task",
        "title": "等待任务执行完成",
        "description": "阻塞等待一个已创建的任务直到进入终态（completed / failed / cancelled）或达到超时秒数；超时不会取消后台任务。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "任务 ID。"},
                "timeout_seconds": {"type": "number", "minimum": 1, "maximum": 3600, "default": 300, "description": "最长等待秒数。"},
                "include_preview": {
                    "type": "string",
                    "enum": ["none", "thumbnail", "full"],
                    "default": "thumbnail",
                    "description": "完成时是否附带产物 ImageContent 预览（默认 thumbnail）。",
                },
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "等待任务执行完成",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_task_details",
        "title": "查看任务 IR 与执行详情",
        "description": "查看任务的完整审计详情，包括原始请求、输入素材、归一化参数、多模态素材理解观察摘要、Context IR 改写后的提示词、所选工作流与阶段时间线。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "任务 ID。"}
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "查看任务 IR 与执行详情",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "list_tasks",
        "title": "列出任务队列与历史",
        "description": "分页查询生成任务列表，支持按媒体类型、状态、模型、session_id 或 client_id 过滤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20, "description": "返回条数（1-100，默认 20）。"},
                "cursor": {"type": "string", "description": "上一页返回的 next_cursor 翻页游标。"},
                "type": {"type": "string", "enum": ["image", "video"], "description": "按媒体类型过滤。"},
                "status": {
                    "type": "string",
                    "enum": ["queued", "running", "cancelling", "completed", "failed", "cancelled"],
                    "description": "按任务状态过滤。",
                },
                "model": {"type": "string", "description": "按模型 ID 过滤。"},
                "session_id": {"type": "string", "description": "按 metadata.session_id 过滤。"},
                "client_id": {"type": "string", "description": "按 metadata.client_id 过滤。"},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "列出任务队列与历史",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "cancel_task",
        "title": "取消指定生成任务",
        "description": "明确停止并取消指定的排队中或执行中任务（不影响其他任务）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "需要取消的任务 ID。"},
                "reason": {"type": "string", "maxLength": 500, "description": "可选取消原因说明。"},
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "取消指定生成任务",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "retry_task",
        "title": "从失败断点重试任务",
        "description": "从失败断点重试状态为 failed 的任务。默认复用已完成的素材理解缓存与 Context IR 结果，也可设 refresh_media_understanding=true 强制重新理解与改写。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "失败的任务 ID。"},
                "refresh_media_understanding": {
                    "type": "boolean",
                    "default": False,
                    "description": "是否强制重新执行多模态素材理解与 Context IR。",
                },
                "wait": {"type": "boolean", "default": False, "description": "受理重试后是否阻塞等待任务完成（默认 false）。"},
                "wait_timeout_seconds": {"type": "number", "minimum": 1, "maximum": 3600, "default": 300, "description": "wait=true 时的最长等待秒数。"},
                "include_preview": {
                    "type": "string",
                    "enum": ["none", "thumbnail", "full"],
                    "default": "thumbnail",
                    "description": "wait=true 且任务完成时是否附带 ImageContent 预览。",
                },
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "从失败断点重试任务",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
]

_TOOLS_BY_NAME: dict[str, dict[str, Any]] = {tool["name"]: tool for tool in MCP_TOOLS}

MCP_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "comfyui2api://health",
        "name": "ComfyUI2API 健康与实例状态",
        "description": "当前网关与已启用 ComfyUI 实例的健康状态与队列概览 JSON。",
        "mimeType": "application/json",
    },
    {
        "uri": "comfyui2api://models",
        "name": "已启用图片与视频模型目录",
        "description": "网关所有已启用的图片与视频模型能力列表 JSON。",
        "mimeType": "application/json",
    },
]

MCP_RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {
        "uriTemplate": "comfyui2api://models/{model_id}",
        "name": "单个模型完整能力规范",
        "description": "指定 model_id 的完整能力与参数 Schema JSON。",
        "mimeType": "application/json",
    },
    {
        "uriTemplate": "comfyui2api://tasks/{task_id}",
        "name": "生成任务状态与产物",
        "description": "指定 task_id 的最新状态与产物 URL JSON。",
        "mimeType": "application/json",
    },
    {
        "uriTemplate": "comfyui2api://tasks/{task_id}/details",
        "name": "生成任务 IR 与阶段详情",
        "description": "指定 task_id 的原始请求、素材观察、Context IR 提示词与执行步骤 JSON。",
        "mimeType": "application/json",
    },
]


def _tool_success(
    payload: dict[str, Any],
    *,
    protocol_version: str,
    extra_content: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    content: list[dict[str, Any]] = [
        {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2, default=str)}
    ]
    if extra_content:
        content.extend(extra_content)
    result: dict[str, Any] = {"content": content, "isError": False}
    if protocol_version >= "2025-06-18":
        result["structuredContent"] = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
    return result


def _tool_error(
    code: str,
    message: str,
    *,
    protocol_version: str,
    details: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    error_obj: dict[str, Any] = {"code": code, "message": message}
    if details:
        error_obj["details"] = details
    payload = {"error": error_obj}
    result: dict[str, Any] = {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        "isError": True,
    }
    if protocol_version >= "2025-06-18":
        result["structuredContent"] = payload
    return result


async def _build_health_payload(request: Request, include_instances: bool = True) -> dict[str, Any]:
    manager = request.app.state.manager
    admin = request.app.state.admin
    settings = request.app.state.settings
    try:
        system = await manager.comfy.system_stats()
        primary = {"ok": True, "system": system.get("system", {}), "devices": system.get("devices", [])}
    except ComfyUIError as exc:
        primary = {"ok": False, "code": exc.code, "message": str(exc)}

    payload: dict[str, Any] = {
        "service": "comfyui2api",
        "version": SERVER_VERSION,
        "status": "ready" if primary.get("ok") else "degraded",
        "comfyui": primary,
        "counts": admin.counts(),
    }
    if include_instances:
        instances_status = []
        for item in admin.list_comfyui_instances():
            if not item.get("enabled"):
                continue
            full = admin.get_with_secrets("comfyui_instances", item["id"])
            if not full:
                continue
            health = await check_instance_health(settings, manager.comfy._transport, full)
            instances_status.append(
                {
                    "id": item["id"],
                    "name": item.get("name", item["id"]),
                    **health,
                }
            )
        payload["instances"] = instances_status
    return payload


def _build_video_content(arguments: dict[str, Any], request: Request) -> list[dict[str, Any]]:
    raw_content = arguments.get("content")
    if raw_content is not None:
        if not isinstance(raw_content, list):
            raise ValueError("content 必须是数组")
        normalized_items: list[dict[str, Any]] = []
        for item in raw_content:
            if not isinstance(item, dict):
                raise ValueError("content 中的每一项必须是对象")
            copied = dict(item)
            for media_key in ("image_url", "video_url", "audio_url"):
                if media_key in copied and copied[media_key] is not None:
                    copied[media_key] = _normalize_media_source(copied[media_key], request)
            normalized_items.append(copied)
        return normalized_items

    prompt = arguments.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("未提供 content 时必须传入非空 prompt")

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if arguments.get("first_frame") is not None:
        content.append(
            {
                "type": "image_url",
                "image_url": _normalize_media_source(arguments["first_frame"], request),
                "role": "first_frame",
            }
        )
    if arguments.get("last_frame") is not None:
        content.append(
            {
                "type": "image_url",
                "image_url": _normalize_media_source(arguments["last_frame"], request),
                "role": "last_frame",
            }
        )
    for field, item_type, media_key, role in (
        ("reference_images", "image_url", "image_url", "reference_image"),
        ("reference_videos", "video_url", "video_url", "reference_video"),
        ("reference_audios", "audio_url", "audio_url", "reference_audio"),
    ):
        items = arguments.get(field)
        if items is None:
            continue
        if not isinstance(items, list):
            raise ValueError(f"{field} 必须是数组")
        for ref in items:
            content.append(
                {
                    "type": item_type,
                    media_key: _normalize_media_source(ref, request),
                    "role": role,
                }
            )
    return content


def _opt_bool(arguments: dict[str, Any], key: str, default: bool) -> bool:
    val = arguments.get(key)
    if val is None:
        return default
    if not isinstance(val, bool):
        raise ValueError(f"参数 {key} 必须是布尔值")
    return val


def _opt_float(
    arguments: dict[str, Any],
    key: str,
    default: float,
    *,
    minimum: float = 0.1,
    maximum: float = 3600.0,
) -> float:
    val = arguments.get(key)
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"参数 {key} 必须是数字")
    fval = float(val)
    if not minimum <= fval <= maximum:
        raise ValueError(f"参数 {key} 必须在 {minimum:g} 到 {maximum:g} 之间")
    return fval


def _opt_str(arguments: dict[str, Any], key: str, default: str = "") -> str:
    val = arguments.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f"参数 {key} 必须是字符串")
    return val


async def _execute_tool(
    request: Request,
    name: str,
    arguments: dict[str, Any],
    *,
    protocol_version: str,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    settings = request.app.state.settings
    admin = request.app.state.admin
    manager = request.app.state.manager

    try:
        schema_props = (_TOOLS_BY_NAME[name].get("inputSchema") or {}).get("properties") or {}
        unknown_keys = sorted(set(arguments.keys()) - set(schema_props.keys()))
        if unknown_keys:
            allowed_list = ", ".join(sorted(schema_props.keys()))
            return _tool_error(
                "VALIDATION_ERROR",
                f"不支持的参数：{', '.join(unknown_keys)}（该工具支持的参数为：{allowed_list}）",
                protocol_version=protocol_version,
            )

        if name == "check_health":
            include_instances = _opt_bool(arguments, "include_instances", True)
            payload = await _build_health_payload(request, include_instances=include_instances)
            return _tool_success(payload, protocol_version=protocol_version)

        if name == "list_models":
            media_type = arguments.get("type")
            if media_type is not None and media_type not in {"image", "video"}:
                return _tool_error("VALIDATION_ERROR", "type 仅支持 image 或 video", protocol_version=protocol_version)
            compact = _opt_bool(arguments, "compact", True)
            models = [public_model(p, settings, option) for p, option in variants(admin)]
            filtered = [m for m in models if media_type is None or m["type"] == media_type]
            items = [_compact_model(m) for m in filtered] if compact else filtered
            return _tool_success({"object": "list", "count": len(items), "data": items}, protocol_version=protocol_version)

        if name == "get_model":
            model_id = _opt_str(arguments, "model_id").strip()
            if not model_id:
                return _tool_error("VALIDATION_ERROR", "必须提供 model_id", protocol_version=protocol_version)
            profile, option = resolve_model(admin, model_id)
            if not profile or not profile.get("enabled"):
                return _tool_error("MODEL_NOT_FOUND", f"模型不存在或已停用：{model_id}", protocol_version=protocol_version)
            result = public_model(profile, settings, option)
            result["id"] = model_id
            return _tool_success(result, protocol_version=protocol_version)

        if name == "generate_image":
            wait = _opt_bool(arguments, "wait", True)
            wait_timeout = _opt_float(arguments, "wait_timeout_seconds", 300.0, minimum=1.0, maximum=3600.0)
            include_preview = _opt_str(arguments, "include_preview", "thumbnail")
            if include_preview not in {"none", "thumbnail", "full"}:
                return _tool_error("VALIDATION_ERROR", "include_preview 仅支持 none、thumbnail 或 full", protocol_version=protocol_version)
            idem_key = _opt_str(arguments, "idempotency_key").strip() or f"mcp-{uuid.uuid4().hex}"

            req_data: dict[str, Any] = {}
            for key in (
                "model",
                "prompt",
                "negative_prompt",
                "ratio",
                "resolution",
                "width",
                "height",
                "n",
                "output_format",
                "seed",
                "context_ir",
                "refresh_media_understanding",
                "workflow_id",
                "parameters",
                "metadata",
            ):
                if key in arguments and arguments[key] is not None:
                    req_data[key] = arguments[key]
            if "images" in arguments and arguments["images"] is not None:
                if not isinstance(arguments["images"], list):
                    return _tool_error("VALIDATION_ERROR", "images 必须是数组", protocol_version=protocol_version)
                req_data["images"] = [_normalize_media_source(item, request) for item in arguments["images"]]
            if "mask" in arguments and arguments["mask"] is not None:
                req_data["mask"] = _normalize_media_source(arguments["mask"], request)

            body = ImageGenerationRequest.model_validate(req_data)
            resp = Response()
            accepted_view = await accept(
                request,
                resp,
                body,
                "image",
                idem_key,
                scope_path="/v1/images/generations",
            )
            replayed = resp.headers.get("Idempotency-Replayed") == "true"
            task_id = accepted_view["id"]
            timed_out = False
            if wait:
                row, timed_out = await _wait_for_terminal(request, task_id, wait_timeout, on_progress=on_progress)
            else:
                row = manager.get(task_id)
            final_view = _enrich_task(request, task_view(row))
            previews, warnings = await _collect_previews(request, row, include_preview if wait else "none")
            payload = {
                "task": final_view,
                "idempotency_key": idem_key,
                "idempotency_replayed": replayed,
                "waited": wait,
                "timed_out": timed_out,
            }
            if warnings:
                payload["preview_warnings"] = warnings
            if final_view["status"] == "failed":
                err = final_view.get("error") or {}
                return {
                    **_tool_success(payload, protocol_version=protocol_version, extra_content=previews),
                    "isError": True,
                }
            return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)

        if name == "generate_video":
            wait = _opt_bool(arguments, "wait", True)
            wait_timeout = _opt_float(arguments, "wait_timeout_seconds", 600.0, minimum=1.0, maximum=3600.0)
            include_preview = _opt_str(arguments, "include_preview", "thumbnail")
            if include_preview not in {"none", "thumbnail"}:
                return _tool_error("VALIDATION_ERROR", "视频 include_preview 仅支持 none 或 thumbnail", protocol_version=protocol_version)
            idem_key = _opt_str(arguments, "idempotency_key").strip() or f"mcp-{uuid.uuid4().hex}"

            req_data = {"content": _build_video_content(arguments, request)}
            for key in (
                "model",
                "mode",
                "duration",
                "ratio",
                "resolution",
                "width",
                "height",
                "generate_audio",
                "sampling_profile",
                "ref_image_size",
                "seed",
                "context_ir",
                "refresh_media_understanding",
                "workflow_id",
                "parameters",
                "metadata",
            ):
                if key in arguments and arguments[key] is not None:
                    req_data[key] = arguments[key]

            body = VideoGenerationRequest.model_validate(req_data)
            resp = Response()
            accepted_view = await accept(
                request,
                resp,
                body,
                "video",
                idem_key,
                scope_path="/v1/videos/generations",
            )
            replayed = resp.headers.get("Idempotency-Replayed") == "true"
            task_id = accepted_view["id"]
            timed_out = False
            if wait:
                row, timed_out = await _wait_for_terminal(request, task_id, wait_timeout, on_progress=on_progress)
            else:
                row = manager.get(task_id)
            final_view = _enrich_task(request, task_view(row))
            previews, warnings = await _collect_previews(request, row, include_preview if wait else "none")
            payload = {
                "task": final_view,
                "idempotency_key": idem_key,
                "idempotency_replayed": replayed,
                "waited": wait,
                "timed_out": timed_out,
            }
            if warnings:
                payload["preview_warnings"] = warnings
            if final_view["status"] == "failed":
                return {
                    **_tool_success(payload, protocol_version=protocol_version, extra_content=previews),
                    "isError": True,
                }
            return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)

        if name == "get_task":
            task_id = _opt_str(arguments, "task_id").strip()
            include_preview = _opt_str(arguments, "include_preview", "none")
            row = manager.get(task_id)
            if not row or row.get("deleted"):
                return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
            previews, warnings = await _collect_previews(request, row, include_preview)
            payload = {"task": _enrich_task(request, task_view(row))}
            if warnings:
                payload["preview_warnings"] = warnings
            return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)

        if name == "wait_for_task":
            task_id = _opt_str(arguments, "task_id").strip()
            timeout_seconds = _opt_float(arguments, "timeout_seconds", 300.0, minimum=1.0, maximum=3600.0)
            include_preview = _opt_str(arguments, "include_preview", "thumbnail")
            row, timed_out = await _wait_for_terminal(request, task_id, timeout_seconds, on_progress=on_progress)
            final_view = _enrich_task(request, task_view(row))
            previews, warnings = await _collect_previews(request, row, include_preview)
            payload = {"task": final_view, "timed_out": timed_out}
            if warnings:
                payload["preview_warnings"] = warnings
            if final_view["status"] == "failed":
                return {
                    **_tool_success(payload, protocol_version=protocol_version, extra_content=previews),
                    "isError": True,
                }
            return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)

        if name == "get_task_details":
            task_id = _opt_str(arguments, "task_id").strip()
            row = manager.get(task_id)
            if not row or row.get("deleted"):
                return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
            return _tool_success(_build_task_details_payload(request, row), protocol_version=protocol_version)

        if name == "list_tasks":
            raw_limit = 20 if arguments.get("limit") is None else arguments.get("limit")
            if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 100:
                return _tool_error("VALIDATION_ERROR", "limit 必须是 1 到 100 之间的整数", protocol_version=protocol_version)
            media_type = arguments.get("type")
            status_filter = arguments.get("status")
            model_filter = arguments.get("model")
            session_id = arguments.get("session_id")
            client_id = arguments.get("client_id")
            cursor = arguments.get("cursor")
            filters = [media_type, status_filter, model_filter, session_id, client_id]
            before = None
            if cursor:
                try:
                    saved = json.loads(base64.urlsafe_b64decode(str(cursor)))
                    if saved["filters"] != filters:
                        raise ValueError()
                    before = tuple(saved["before"])
                except Exception:
                    return _tool_error("INVALID_CURSOR", "游标无效或筛选条件发生变化", protocol_version=protocol_version)
            rows = manager.store.list_tasks(
                limit=raw_limit + 1,
                before=before,
                media_type=media_type,
                status=status_filter,
                model=model_filter,
                session_id=session_id,
                client_id=client_id,
            )
            more = len(rows) > raw_limit
            rows = rows[:raw_limit]
            next_cursor = (
                base64.urlsafe_b64encode(
                    json.dumps({"before": [rows[-1]["created_at"], rows[-1]["id"]], "filters": filters}).encode()
                ).decode()
                if more
                else None
            )
            return _tool_success(
                {
                    "object": "list",
                    "data": [_enrich_task(request, task_view(r)) for r in rows],
                    "next_cursor": next_cursor,
                    "has_more": more,
                },
                protocol_version=protocol_version,
            )

        if name == "cancel_task":
            task_id = _opt_str(arguments, "task_id").strip()
            reason = _opt_str(arguments, "reason").strip() or "mcp_request"
            row = manager.get(task_id)
            if not row or row.get("deleted"):
                return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
            updated = await manager.cancel(task_id, reason)
            return _tool_success({"task": _enrich_task(request, task_view(updated))}, protocol_version=protocol_version)

        if name == "retry_task":
            task_id = _opt_str(arguments, "task_id").strip()
            refresh = _opt_bool(arguments, "refresh_media_understanding", False)
            wait = _opt_bool(arguments, "wait", False)
            wait_timeout = _opt_float(arguments, "wait_timeout_seconds", 300.0, minimum=1.0, maximum=3600.0)
            include_preview = _opt_str(arguments, "include_preview", "thumbnail")
            existing = manager.get(task_id)
            if not existing or existing.get("deleted"):
                return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
            try:
                row = await manager.retry(task_id, refresh_media_understanding=refresh)
            except TaskStateError as exc:
                return _tool_error(exc.code, str(exc), protocol_version=protocol_version)
            if row is None:
                return _tool_error("TASK_NOT_FOUND", f"任务不存在或已删除：{task_id}", protocol_version=protocol_version)
            timed_out = False
            if wait:
                row, timed_out = await _wait_for_terminal(request, task_id, wait_timeout, on_progress=on_progress)
            final_view = _enrich_task(request, task_view(row))
            previews, warnings = await _collect_previews(request, row, include_preview if wait else "none")
            payload = {"task": final_view, "waited": wait, "timed_out": timed_out}
            if warnings:
                payload["preview_warnings"] = warnings
            if final_view["status"] == "failed":
                return {
                    **_tool_success(payload, protocol_version=protocol_version, extra_content=previews),
                    "isError": True,
                }
            return _tool_success(payload, protocol_version=protocol_version, extra_content=previews)

        raise KeyError(name)

    except ValidationError as exc:
        # Never echo raw media inputs back into LLM context.
        details = [{"loc": [str(part) for part in err["loc"]], "message": err["msg"]} for err in exc.errors()]
        msg = "; ".join(err["msg"] for err in exc.errors())
        return _tool_error("VALIDATION_ERROR", msg, protocol_version=protocol_version, details=details)
    except HTTPException as exc:
        if isinstance(exc.detail, dict):
            code = str(exc.detail.get("code") or f"HTTP_{exc.status_code}")
            message = str(exc.detail.get("message") or exc.detail)
        else:
            code = f"HTTP_{exc.status_code}"
            message = str(exc.detail)
        return _tool_error(code, message, protocol_version=protocol_version)
    except ValueError as exc:
        return _tool_error("VALIDATION_ERROR", str(exc), protocol_version=protocol_version)


async def _read_resource(request: Request, uri: str) -> dict[str, Any]:
    settings = request.app.state.settings
    admin = request.app.state.admin
    manager = request.app.state.manager

    if uri == "comfyui2api://health":
        data = await _build_health_payload(request, include_instances=True)
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2, default=str)}]}

    if uri == "comfyui2api://models":
        models = [public_model(p, settings, option) for p, option in variants(admin)]
        data = {"object": "list", "data": models}
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2, default=str)}]}

    model_match = re.fullmatch(r"comfyui2api://models/([A-Za-z0-9._:-]+)", uri)
    if model_match:
        model_id = model_match.group(1)
        profile, option = resolve_model(admin, model_id)
        if not profile or not profile.get("enabled"):
            raise ValueError(f"模型不存在或已停用：{model_id}")
        result = public_model(profile, settings, option)
        result["id"] = model_id
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(result, ensure_ascii=False, indent=2, default=str)}]}

    task_match = re.fullmatch(r"comfyui2api://tasks/([A-Za-z0-9_-]+)(/details)?", uri)
    if task_match:
        task_id, is_details = task_match.group(1), bool(task_match.group(2))
        row = manager.get(task_id)
        if not row or row.get("deleted"):
            raise ValueError(f"任务不存在或已删除：{task_id}")
        data = _build_task_details_payload(request, row) if is_details else _enrich_task(request, task_view(row))
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2, default=str)}]}

    raise ValueError(f"未知的资源 URI：{uri}")


def _jsonrpc_error(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": err}


def _jsonrpc_result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _negotiate_version(requested: Any) -> str:
    if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return SUPPORTED_PROTOCOL_VERSION_LATEST


SUPPORTED_PROTOCOL_VERSION_LATEST = SUPPORTED_PROTOCOL_VERSIONS[0]


async def _dispatch_single(
    request: Request,
    message: Any,
    *,
    protocol_version: str,
    on_notification: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Handle one JSON-RPC 2.0 object. Returns (response_or_none, new_session_protocol_or_none)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        req_id = message.get("id") if isinstance(message, dict) else None
        return _jsonrpc_error(req_id, -32600, "Invalid Request: must be a JSON-RPC 2.0 object"), None

    has_id = "id" in message
    req_id = message.get("id")
    method = message.get("method")

    # Client JSON-RPC response or notification without a request id
    if method is None:
        if has_id and ("result" in message or "error" in message):
            return None, None
        return _jsonrpc_error(req_id, -32600, "Invalid Request: missing method"), None

    if not isinstance(method, str):
        return _jsonrpc_error(req_id, -32600, "Invalid Request: method must be a string"), None

    params = message.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return (_jsonrpc_error(req_id, -32602, "Invalid params: expected an object"), None) if has_id else (None, None)

    if not has_id or method.startswith("notifications/"):
        # Notification (e.g. notifications/initialized, notifications/cancelled)
        return None, None

    if method == "initialize":
        negotiated = _negotiate_version(params.get("protocolVersion"))
        result = {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {
                "name": "comfyui2api",
                "version": SERVER_VERSION,
            },
            "instructions": MCP_INSTRUCTIONS,
        }
        return _jsonrpc_result(req_id, result), negotiated

    if method == "ping":
        return _jsonrpc_result(req_id, {}), None

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": MCP_TOOLS}), None

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or tool_name not in _TOOLS_BY_NAME:
            return _jsonrpc_error(req_id, -32602, f"Unknown tool: {tool_name}"), None
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        elif not isinstance(arguments, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid tool arguments: expected an object"), None

        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        progress_token = meta.get("progressToken")
        progress_cb: ProgressCallback | None = None
        if progress_token is not None and on_notification is not None:
            async def _report(progress: float, total: float, text: str) -> None:
                await on_notification(
                    {
                        "jsonrpc": "2.0",
                        "method": "notifications/progress",
                        "params": {
                            "progressToken": progress_token,
                            "progress": progress,
                            "total": total,
                            "message": text,
                        },
                    }
                )
            progress_cb = _report

        tool_result = await _execute_tool(
            request,
            tool_name,
            arguments,
            protocol_version=protocol_version,
            on_progress=progress_cb,
        )
        return _jsonrpc_result(req_id, tool_result), None

    if method == "resources/list":
        return _jsonrpc_result(req_id, {"resources": MCP_RESOURCES}), None

    if method == "resources/templates/list":
        return _jsonrpc_result(req_id, {"resourceTemplates": MCP_RESOURCE_TEMPLATES}), None

    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri.strip():
            return _jsonrpc_error(req_id, -32602, "Invalid params: missing resource uri"), None
        try:
            read_result = await _read_resource(request, uri.strip())
        except ValueError as exc:
            return _jsonrpc_error(req_id, -32002, str(exc), {"uri": uri}), None
        return _jsonrpc_result(req_id, read_result), None

    if method == "prompts/list":
        return _jsonrpc_result(req_id, {"prompts": []}), None

    if method == "logging/setLevel":
        return _jsonrpc_result(req_id, {}), None

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}"), None


def _wants_sse_only(accept_header: str) -> bool:
    lowered = accept_header.lower()
    return "text/event-stream" in lowered and "application/json" not in lowered and "*/*" not in lowered


def _allows_sse(accept_header: str) -> bool:
    return "text/event-stream" in accept_header.lower()


def _has_progress_token(payload: Any) -> bool:
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if not isinstance(item, dict) or item.get("method") != "tools/call":
            continue
        params = item.get("params")
        if isinstance(params, dict) and isinstance(params.get("_meta"), dict):
            if params["_meta"].get("progressToken") is not None:
                return True
    return False


def _sse_frame(event: str, data: Any) -> str:
    serialized = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"event: {event}\ndata: {serialized}\n\n"


@mcp_router.post("/mcp")
@mcp_router.post("/mcp/")
async def mcp_post(request: Request) -> Response:
    require_auth(request, request.app.state.settings)
    registry = _registry(request)

    header_version = (request.headers.get("mcp-protocol-version") or "").strip()
    if header_version and header_version not in SUPPORTED_PROTOCOL_VERSIONS:
        return JSONResponse(
            status_code=400,
            content=_jsonrpc_error(None, -32600, f"Unsupported MCP-Protocol-Version: {header_version}"),
        )

    session_id = (request.headers.get("mcp-session-id") or "").strip() or None
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(status_code=400, content=_jsonrpc_error(None, -32700, "Parse error: invalid JSON"))

    is_batch = isinstance(payload, list)
    messages = payload if is_batch else [payload]
    if is_batch and not messages:
        return JSONResponse(status_code=400, content=_jsonrpc_error(None, -32600, "Invalid Request: empty batch"))

    is_init = any(isinstance(m, dict) and m.get("method") == "initialize" for m in messages)
    if session_id and not is_init and registry.is_deleted(session_id):
        return JSONResponse(status_code=404, content=_jsonrpc_error(None, -32001, "MCP session expired or terminated"))

    session_state = None if is_init else registry.touch_or_adopt(session_id, header_version or DEFAULT_PROTOCOL_VERSION)
    effective_version = (
        header_version
        or (session_state or {}).get("protocol_version")
        or DEFAULT_PROTOCOL_VERSION
    )

    accept_header = request.headers.get("accept", "")
    stream_sse = _wants_sse_only(accept_header) or (_allows_sse(accept_header) and _has_progress_token(payload))

    if stream_sse:
        out_queue: asyncio.Queue[str | None] = asyncio.Queue()
        preallocated_sid = uuid.uuid4().hex if is_init else None
        if preallocated_sid is not None:
            registry._put(preallocated_sid, effective_version)
        response_headers: dict[str, str] = {
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
        active_sse_sid = preallocated_sid or session_id
        if active_sse_sid:
            response_headers["Mcp-Session-Id"] = active_sse_sid

        async def _notify(note: dict[str, Any]) -> None:
            await out_queue.put(_sse_frame("message", note))

        async def _runner() -> None:
            try:
                responses: list[dict[str, Any]] = []
                current_version = effective_version
                for msg in messages:
                    resp_obj, negotiated = await _dispatch_single(
                        request,
                        msg,
                        protocol_version=current_version,
                        on_notification=_notify,
                    )
                    if negotiated and preallocated_sid is not None:
                        registry._put(preallocated_sid, negotiated)
                        current_version = negotiated
                    if resp_obj is not None:
                        responses.append(resp_obj)
                if responses:
                    final_payload: Any = responses if is_batch else responses[0]
                    await out_queue.put(_sse_frame("message", final_payload))
            finally:
                await out_queue.put(None)

        async def _event_generator():
            task = asyncio.create_task(_runner())
            try:
                while True:
                    try:
                        chunk = await asyncio.wait_for(out_queue.get(), timeout=SSE_KEEPALIVE_SECONDS)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    if chunk is None:
                        break
                    yield chunk
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

        return StreamingResponse(_event_generator(), media_type="text/event-stream", headers=response_headers)

    responses: list[dict[str, Any]] = []
    issued_session_id: str | None = None
    for msg in messages:
        resp_obj, negotiated = await _dispatch_single(
            request,
            msg,
            protocol_version=effective_version,
            on_notification=None,
        )
        if negotiated is not None:
            issued_session_id = registry.create(negotiated)
            effective_version = negotiated
        if resp_obj is not None:
            responses.append(resp_obj)

    headers: dict[str, str] = {"Cache-Control": "no-store"}
    active_sid = issued_session_id or session_id
    if active_sid:
        headers["Mcp-Session-Id"] = active_sid

    if not responses:
        return Response(status_code=202, headers=headers)

    body_out: Any = responses if is_batch else responses[0]
    return JSONResponse(status_code=200, content=body_out, headers=headers)


@mcp_router.get("/mcp")
@mcp_router.get("/mcp/")
async def mcp_get(request: Request) -> Response:
    require_auth(request, request.app.state.settings)
    # Per MCP Streamable HTTP specification, returning 405 Method Not Allowed on GET
    # signals cleanly that this server does not push unsolicited out-of-band GET SSE
    # streams (progress notifications stream inline on POST /mcp responses).
    return Response(status_code=405, headers={"Allow": "POST, DELETE"})


@mcp_router.delete("/mcp")
@mcp_router.delete("/mcp/")
async def mcp_delete(request: Request) -> Response:
    require_auth(request, request.app.state.settings)
    session_id = (request.headers.get("mcp-session-id") or "").strip()
    if not session_id:
        return JSONResponse(status_code=400, content={"detail": "Missing Mcp-Session-Id header"})
    registry = _registry(request)
    if registry.is_deleted(session_id):
        return Response(status_code=404)
    registry.delete(session_id)
    return Response(status_code=204)


@mcp_router.get("/mcp/sse")
async def mcp_legacy_sse(request: Request) -> StreamingResponse:
    """Legacy MCP 2024-11-05 HTTP+SSE transport endpoint."""
    require_auth(request, request.app.state.settings)
    registry = _registry(request)
    session_id, queue = registry.open_sse()
    endpoint_url = f"/mcp/messages?session_id={session_id}"

    async def _stream():
        try:
            yield _sse_frame("endpoint", endpoint_url)
            while not getattr(request.app.state.manager, "_stopping", False):
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=SSE_KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if item is None:
                    break
                yield _sse_frame("message", item)
        finally:
            registry.close_sse(session_id)

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@mcp_router.post("/mcp/messages")
async def mcp_legacy_messages(request: Request, session_id: str = Query(..., min_length=1)) -> Response:
    """Message submission endpoint paired with ``GET /mcp/sse``."""
    require_auth(request, request.app.state.settings)
    registry = _registry(request)
    queue = registry.get_sse(session_id)
    if queue is None:
        return JSONResponse(status_code=404, content=_jsonrpc_error(None, -32001, "SSE session not found"))

    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(status_code=400, content=_jsonrpc_error(None, -32700, "Parse error: invalid JSON"))

    is_batch = isinstance(payload, list)
    messages = payload if is_batch else [payload]

    async def _notify(note: dict[str, Any]) -> None:
        await queue.put(note)

    responses: list[dict[str, Any]] = []
    for msg in messages:
        resp_obj, _ = await _dispatch_single(
            request,
            msg,
            protocol_version="2024-11-05",
            on_notification=_notify,
        )
        if resp_obj is not None:
            responses.append(resp_obj)

    if responses:
        await queue.put(responses if is_batch else responses[0])
    return Response(status_code=202, content="Accepted")

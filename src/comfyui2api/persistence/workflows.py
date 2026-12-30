"""Read legacy workflow rows and validate model workflow updates before storage."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from comfyui2api.persistence.bindings import normalise_bindings
from comfyui2api.persistence.json_fields import decode_json, encode_json


def read_api_graph(path: Any) -> dict[str, Any] | None:
    raw_path = str(path or "").strip()
    if not raw_path:
        return None
    candidate = Path(raw_path)
    if not candidate.is_file():
        return None
    try:
        payload = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _canonical_api_json(value: Any) -> tuple[str, dict[str, Any] | None]:
    if value is None or value == "":
        return "", None
    payload = decode_json(value, None)
    if not isinstance(payload, dict) or not payload:
        raise ValueError("ComfyUI API JSON 必须是非空对象")
    for node_id, node in payload.items():
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError("ComfyUI API JSON 的节点 ID 必须是非空字符串")
        if not isinstance(node, dict) or not isinstance(node.get("class_type"), str) or not node["class_type"].strip():
            raise ValueError(f"节点 {node_id} 必须包含 class_type")
        if not isinstance(node.get("inputs"), dict):
            raise ValueError(f"节点 {node_id} 必须包含 inputs 对象")
    return encode_json(payload), payload


def materialise_workflow(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep old database rows readable even if their graph or bindings are invalid."""
    item = dict(raw)
    path = str(item.get("path") or item.get("workflow_path") or "").strip()
    api_text = str(item.get("api_json") or "").strip()
    graph = None
    if api_text:
        try:
            api_text, graph = _canonical_api_json(api_text)
        except ValueError:
            pass
    elif path:
        graph = read_api_graph(path)
        if graph is not None:
            api_text = encode_json(graph)
    item["path"] = path
    item["api_json"] = api_text
    if graph is not None:
        try:
            item["input_bindings"] = normalise_bindings(item.get("input_bindings"), graph, str(item.get("id") or "workflow"))
        except ValueError:
            item["input_bindings"] = []
    else:
        item["input_bindings"] = decode_json(item.get("input_bindings"), [])
    item["api_json_configured"] = bool(api_text)
    return item


def legacy_workflow(row: dict[str, Any]) -> list[dict[str, Any]]:
    item = {
        "id": "default",
        "name": "默认工作流",
        "path": str(row.get("workflow_path") or "").strip(),
        "comfyui_url": str(row.get("comfyui_url") or ""),
        "comfyui_token": str(row.get("comfyui_token") or ""),
        "output_node_id": str(row.get("output_node_id") or "7"),
        "enabled": True,
    }
    return [materialise_workflow(item)]


def public_workflows(workflows: Any) -> list[dict[str, Any]]:
    result = []
    for raw in workflows if isinstance(workflows, list) else []:
        if not isinstance(raw, dict):
            continue
        item = materialise_workflow(raw)
        item["comfyui_token_configured"] = bool(item.pop("comfyui_token", ""))
        result.append(item)
    return result


def _graph_for_write(
    workflow_id: str, raw: dict, previous: dict,
) -> tuple[str, str, dict[str, Any] | None]:
    path = str(
        raw.get("path") or raw.get("workflow_path") or previous.get("path") or previous.get("workflow_path") or ""
    ).strip()
    value = raw.get("api_json", previous.get("api_json"))
    if value in (None, "") and path:
        graph = read_api_graph(path)
        value = encode_json(graph) if graph is not None else ""
    text, graph = _canonical_api_json(value)
    if not text and not path:
        raise ValueError(f"工作流 {workflow_id} 缺少 ComfyUI API JSON")
    return path, text, graph


def _guess_output_node_id(graph: dict[str, Any]) -> str:
    for node_id, node in graph.items():
        class_type = str(node.get("class_type") or "").lower()
        if "savevideo" in class_type or "output" in class_type:
            return str(node_id)
    return next(iter(graph), "7")


def _output_node_id(workflow_id: str, graph: dict | None, raw: dict, previous: dict, legacy: dict) -> str:
    node_id = str(raw.get("output_node_id") or previous.get("output_node_id") or legacy.get("output_node_id") or "").strip()
    explicit_graph = "api_json" in raw or bool(previous.get("api_json"))
    if graph is not None and explicit_graph and node_id not in graph:
        if "output_node_id" in raw or "output_node_id" in previous:
            raise ValueError(f"工作流 {workflow_id} 的输出节点不存在：{node_id}")
        return _guess_output_node_id(graph)
    return node_id or "7"


def _legacy_token(raw: dict, previous: dict) -> str:
    token = raw.get("comfyui_token")
    if token is None:
        token = raw.get("token")
    if token is None or not str(token).strip():
        token = previous.get("comfyui_token", "")
    return str(token or "")


def _normalise_workflow(workflow_id: str, raw: dict, previous: dict, legacy: dict) -> dict[str, Any]:
    path, text, graph = _graph_for_write(workflow_id, raw, previous)
    value = raw.get("input_bindings", previous.get("input_bindings"))
    bindings = normalise_bindings(value, graph, workflow_id) if graph is not None else decode_json(value, [])
    url = raw.get("comfyui_url") or raw.get("url") or previous.get("comfyui_url") or legacy.get("comfyui_url")
    return {
        "id": workflow_id,
        "name": str(raw.get("name") or previous.get("name") or workflow_id).strip() or workflow_id,
        "path": path,
        "api_json": text,
        "input_bindings": bindings,
        "comfyui_instance_id": raw.get("comfyui_instance_id", previous.get("comfyui_instance_id")),
        "comfyui_url": str(url or "").strip(),
        "comfyui_token": _legacy_token(raw, previous),
        "output_node_id": _output_node_id(workflow_id, graph, raw, previous, legacy),
        "enabled": bool(raw.get("enabled", previous.get("enabled", True))),
    }


def _workflow_items(value: Any, existing: list | None, legacy: dict) -> list:
    items = (existing or legacy_workflow(legacy)) if value is None else decode_json(value, None)
    if not isinstance(items, list) or not items:
        raise ValueError("视频模型至少需要配置一个 ComfyUI API JSON 工作流")
    return items


def normalise_workflows(
    value: Any,
    *,
    legacy: dict[str, Any] | None = None,
    existing: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Merge partial workflow edits by ID, retaining the order of the submitted list."""
    legacy = legacy or {}
    items = _workflow_items(value, existing, legacy)
    by_id = {
        str(item["id"]): item for item in existing or []
        if isinstance(item, dict) and item.get("id")
    }
    result = {}
    for index, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {index} 个工作流配置必须是对象")
        workflow_id = str(raw.get("id") or f"workflow-{index}").strip()
        if not workflow_id or workflow_id in result:
            raise ValueError("工作流 id 必须非空且唯一")
        result[workflow_id] = _normalise_workflow(workflow_id, raw, by_id.get(workflow_id, {}), legacy)
    if not any(item["enabled"] for item in result.values()):
        raise ValueError("至少需要启用一个 ComfyUI API JSON 工作流")
    return list(result.values())


def _patch_first_workflow(existing: list[dict], payload: dict) -> list[dict]:
    # Scalar PATCH fields target the first row even when another row is enabled.
    items = [dict(item) for item in existing]
    for key in ("workflow_path", "comfyui_url", "comfyui_token", "output_node_id", "api_json", "input_bindings"):
        if key in payload:
            items[0]["path" if key == "workflow_path" else key] = payload[key]
    return items


def workflows_for_write(payload: dict[str, Any], existing_raw: dict[str, Any]) -> list[dict[str, Any]]:
    existing = decode_json(existing_raw.get("workflows_json"), None)
    if not isinstance(existing, list) or not existing:
        existing = legacy_workflow(existing_raw) if existing_raw else None
    value = payload.get("workflows_json", payload.get("workflows"))
    legacy = {
        "workflow_path": payload.get("workflow_path", existing_raw.get("workflow_path", "")),
        "comfyui_url": payload.get("comfyui_url", existing_raw.get("comfyui_url", "")),
        "comfyui_token": payload.get("comfyui_token", existing_raw.get("comfyui_token", "")),
        "output_node_id": payload.get("output_node_id", existing_raw.get("output_node_id", "7")),
    }
    if value is None and existing:
        value = _patch_first_workflow(existing, payload)
    return normalise_workflows(value, legacy=legacy, existing=existing)

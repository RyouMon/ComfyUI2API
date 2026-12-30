"""Infer and validate the input bindings saved with a ComfyUI workflow."""
from __future__ import annotations

from typing import Any

from comfyui2api.persistence.json_fields import decode_json

# The original H3 template predates per-node comfyui2api annotations.
_H3_BINDINGS = (
    ("prompt", "提示词", "8", "value"),
    ("seed", "随机种子", "60", "noise_seed"),
    ("media_state", "媒体引用状态", "2", "media_state"),
    ("mode", "生成模式", "3", "mode"),
    ("resolution", "分辨率", "3", "resolution"),
    ("ratio", "画面比例", "3", "aspect_ratio"),
    ("width", "画面宽度", "3", "width"),
    ("height", "画面高度", "3", "height"),
    ("seconds", "时长（秒）", "3", "seconds"),
    ("keyframe_role", "首尾帧角色", "3", "keyframe_role"),
    ("ref_image_size", "参考图尺寸", "3", "ref_image_size"),
    ("filename_prefix", "输出文件前缀", "7", "filename_prefix"),
)


def _annotations(node: Any) -> dict:
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        return {}
    meta = node.get("_meta")
    annotations = meta.get("comfyui2api") if isinstance(meta, dict) else None
    return annotations if isinstance(annotations, dict) else {}


def _h3_bindings(graph: dict[str, Any]) -> list[dict[str, str]]:
    bindings = []
    for key, label, node_id, field in _H3_BINDINGS:
        node = graph.get(node_id)
        if isinstance(node, dict) and isinstance(node.get("inputs"), dict) and field in node["inputs"]:
            bindings.append({"key": key, "label": label, "node_id": node_id, "field": field})
    return bindings


def default_input_bindings(graph: dict[str, Any]) -> list[dict[str, str]]:
    """Keep the first valid annotation for each key, or fall back to the H3 layout."""
    annotated = {}
    for node_id, node in graph.items():
        for field, value in _annotations(node).items():
            key = str(value or "").strip()
            if key and field in node["inputs"] and key not in annotated:
                annotated[key] = {"key": key, "label": key, "node_id": str(node_id), "field": str(field)}
    return list(annotated.values()) if annotated else _h3_bindings(graph)


def _binding_fields(raw: dict[str, Any], workflow_id: str) -> dict[str, str]:
    key = str(raw.get("key") or "").strip()
    node_id = str(raw.get("node_id") or raw.get("nodeId") or "").strip()
    field = str(raw.get("field") or "").strip()
    label = str(raw.get("label") or key).strip() or key
    if not key or not node_id or not field:
        raise ValueError(f"工作流 {workflow_id} 的输入绑定必须包含 key、node_id 和 field")
    return {"key": key, "label": label, "node_id": node_id, "field": field}


def _validate_target(graph: dict[str, Any], binding: dict[str, str], workflow_id: str) -> None:
    node_id, field = binding["node_id"], binding["field"]
    node = graph.get(node_id)
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        raise ValueError(f"工作流 {workflow_id} 的输入绑定节点不存在：{node_id}")
    if field not in node["inputs"]:
        raise ValueError(f"工作流 {workflow_id} 的输入字段不存在：{node_id}.{field}")


def normalise_bindings(value: Any, graph: dict[str, Any] | None, workflow_id: str) -> list[dict[str, str]]:
    """An omitted binding list enables inference. An explicit empty list stays empty."""
    items = default_input_bindings(graph or {}) if value is None else decode_json(value, None)
    if not isinstance(items, list):
        raise ValueError(f"工作流 {workflow_id} 的输入绑定必须是数组")
    bindings = {}
    for index, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"工作流 {workflow_id} 的第 {index} 个输入绑定必须是对象")
        binding = _binding_fields(raw, workflow_id)
        key = binding["key"]
        if key in bindings:
            raise ValueError(f"工作流 {workflow_id} 的输入绑定 key 不能重复：{key}")
        if graph is not None:
            _validate_target(graph, binding, workflow_id)
        bindings[key] = binding
    return list(bindings.values())

from __future__ import annotations

import copy
import json
import math
import secrets
from pathlib import Path

from comfyui2api.core.exceptions import WorkflowError
from comfyui2api.workflows.aspect_ratio import dimensions_for_aspect
from comfyui2api.workflows.capabilities import model_capabilities
from comfyui2api.workflows.normalization import _workflow_items


def _image_options(body, caps: dict) -> tuple[str, str]:
    mode = "inpaint" if body.mask else "reference" if body.images else "text"
    if mode not in [m["id"] for m in caps["modes"]]:
        raise ValueError("模型未声明此图片生成模式：" + mode)
    if len(body.images) > caps["max_images"] or body.n > caps["n"]["max"]:
        raise ValueError("参考图或输出数量超出模型能力")
    if body.negative_prompt is not None and not caps["negative_prompt"]:
        raise ValueError("该模型不支持反向提示词")
    output_format = body.output_format or caps["defaults"]["output_format"]
    if output_format not in caps["output_formats"]:
        raise ValueError("模型未声明此输出格式")
    return mode, output_format


def _image_size(
    body, dim: dict, resolution: str, ratio: str, fallback_ratio: str
) -> tuple[int, int]:
    if resolution == "custom":
        width, height = body.width, body.height
        if not width or not height:
            raise ValueError("自定义分辨率必须提供宽高")
    elif ratio == "auto":
        a, b = map(int, fallback_ratio.split(":"))
        area = float(resolution[:-2]) * 1048576
        width, height = dimensions_for_aspect(
            a, b, area, min_dim=dim["min"], max_dim=dim["max"], step=dim["step"]
        )
    else:
        a, b = map(int, ratio.split(":"))
        area = float(resolution[:-2]) * 1048576
        width = round(math.sqrt(area * a / b) / dim["step"]) * dim["step"]
        height = round(math.sqrt(area * b / a) / dim["step"]) * dim["step"]
    if any(
        x < dim["min"] or x > dim["max"] or x % dim["step"] for x in (width, height)
    ):
        raise ValueError("图片宽高超出模型范围或未按步长对齐")
    return width, height


def _image_dimensions(body, caps: dict) -> dict:
    ratio = body.ratio or caps["defaults"]["ratio"]
    resolution = body.resolution or caps["defaults"]["resolution"]
    if resolution not in caps["resolutions"] or (
        resolution != "custom" and ratio not in caps["ratios"]
    ):
        raise ValueError("比例或分辨率不在模型声明范围内")
    dim = caps["custom_dimensions"]
    concrete_ratios = [r for r in caps["ratios"] if r != "auto"]
    fallback_ratio = concrete_ratios[0] if concrete_ratios else "1:1"
    requested_ratio = None if resolution == "custom" else ratio
    width, height = _image_size(body, dim, resolution, ratio, fallback_ratio)
    if resolution == "custom":
        divisor = math.gcd(width, height)
        ratio = f"{width // divisor}:{height // divisor}"
    return {
        "width": width,
        "height": height,
        "ratio": ratio,
        "resolution": resolution,
        "requested_ratio": requested_ratio,
        "ratio_resolved": requested_ratio != "auto",
        "fallback_ratio": fallback_ratio,
        "custom_dimensions": dim,
    }


def _select_image_workflow(
    body, profile: dict, settings, config: dict, mode: str
) -> tuple[list, dict]:
    workflows = [w for w in _workflow_items(profile, settings) if w["enabled"]]
    workflow_id = body.workflow_id or (config.get("mode_workflows") or {}).get(mode)
    selected = (
        next((w for w in workflows if w["id"] == workflow_id), None)
        if workflow_id
        else workflows[0]
    )
    if selected is None:
        raise ValueError("工作流不存在或已停用")
    return workflows, selected


def normalize_image_request(body, settings, profile: dict) -> dict:
    caps = model_capabilities(profile)
    config = profile.get("config_json") or {}
    mode, output_format = _image_options(body, caps)
    dimensions = _image_dimensions(body, caps)
    workflows, selected = _select_image_workflow(body, profile, settings, config, mode)
    result = {
        "media_type": "image",
        "model": body.model,
        "prompt": body.prompt,
        "original_prompt": body.prompt,
        "negative_prompt": body.negative_prompt or "",
        "mode": mode,
        "generation_mode": mode,
        "seconds": 0,
        "n": body.n,
        "output_format": output_format,
        **dimensions,
        "refresh_media_understanding": bool(
            getattr(body, "refresh_media_understanding", False)
        ),
        "seed": body.seed if body.seed is not None else secrets.randbelow(2**53),
        "images": [source_value(x.model_dump(exclude_none=True)) for x in body.images],
        "videos": [],
        "audios": [],
        "parameters": body.parameters,
        "metadata": body.metadata,
        "workflows": workflows,
        "profile_config": config,
        "context_ir_enabled": bool(profile.get("context_ir_enabled")),
        "explicit_workflow_id": body.workflow_id,
    }
    if profile.get("plans"):
        result["workflow_id"] = selected["id"]
    else:
        apply_workflow(result, selected)
    return result


def source_value(source: dict) -> dict:
    url = source["url"]
    if url.startswith("data:"):
        return {"type": "base64", "data": url, "name": source.get("name", "")}
    return {"type": "url", "url": url, "name": source.get("name", "")}


def apply_workflow(request: dict, selected: dict) -> None:
    request.update(
        comfyui_instance_id=selected.get("comfyui_instance_id"),
        comfyui_instance_name=selected.get("comfyui_instance_name"),
        workflow_id=selected["id"],
        workflow_template_path=selected["path"],
        workflow_api_json=selected.get("api_json", ""),
        workflow_input_bindings=selected.get("input_bindings", []),
        comfyui_url=selected["comfyui_url"],
        comfyui_token=selected["comfyui_token"],
        comfyui_auth_mode=selected.get("comfyui_auth_mode", "bearer"),
        comfyui_auth_username=selected.get("comfyui_auth_username", "comfyui"),
        comfyui_proxy_url=selected.get("comfyui_proxy_url", ""),
        comfyui_tls_verify=bool(selected.get("comfyui_tls_verify", True)),
        output_node_id=selected["output_node_id"],
    )


def _bind_images(
    graph: dict, nid: str, field: str, inputs: dict, uploaded_media: dict
) -> None:
    prefix = field.rsplit(".", 1)[0] + ".image_"
    for name in list(inputs):
        if name.startswith(prefix):
            del inputs[name]
    # H3's Autogrow.TemplatePrefix starts at zero, even when an older
    # API template binds image_1. The empty first socket otherwise
    # breaks canvas import. Named-slot nodes such as Qwen start at 1.
    first_slot = (
        0
        if graph[nid]["class_type"] == "MiniMaxH3ImageConditioning"
        or field == prefix + "0"
        else 1
    )
    for i, ref in enumerate(uploaded_media.get("images", [])):
        node_id = f"gateway_image_{i + 1}"
        filename = "/".join(x for x in (ref.get("subfolder", ""), ref["name"]) if x)
        graph[node_id] = {"class_type": "LoadImage", "inputs": {"image": filename}}
        inputs[prefix + str(first_slot + i)] = [node_id, 0]


def _bind_image_inputs(
    graph: dict, request: dict, uploaded_media: dict, values: dict
) -> list:
    applied = []
    for binding in request.get("workflow_input_bindings", []):
        key, nid, field = binding["key"], str(binding["node_id"]), binding["field"]
        if nid not in graph or field not in graph[nid]["inputs"]:
            raise WorkflowError("图片输入绑定不存在：" + nid + "." + field)
        inputs = graph[nid]["inputs"]
        if key == "images":
            _bind_images(graph, nid, field, inputs, uploaded_media)
            applied.append({**binding, "value": len(uploaded_media.get("images", []))})
        elif key in values and values[key] is not None:
            inputs[field] = values[key]
            applied.append({**binding, "value": values[key]})
        else:
            raise WorkflowError("未声明的图片输入绑定：" + key)
    if not any(b["key"] == "prompt" for b in applied):
        raise WorkflowError("图片工作流必须绑定 prompt")
    return applied


def _output_dependencies(graph: dict, output: str) -> set:
    # Execute only the configured output's dependency closure. Preview/comparison
    # nodes and the canvas's old example files must not generate side effects.
    needed = set()

    def visit(nid):
        if nid in needed:
            return
        needed.add(nid)
        for value in graph[nid].get("inputs", {}).values():
            if (
                isinstance(value, list)
                and len(value) == 2
                and str(value[0]) in graph
                and isinstance(value[1], int)
            ):
                visit(str(value[0]))

    visit(output)
    return needed


def build_image_graph(
    request: dict, uploaded_media: dict, task_id: str, index: int = 0
) -> tuple[dict, dict]:
    raw = request.get("workflow_api_json")
    graph = (
        json.loads(raw)
        if isinstance(raw, str) and raw
        else copy.deepcopy(raw)
        if isinstance(raw, dict)
        else json.loads(
            Path(request["workflow_template_path"]).read_text(encoding="utf-8")
        )
    )
    values = {
        k: request.get(k)
        for k in ("prompt", "negative_prompt", "width", "height", "ratio", "resolution")
    }
    values.update(
        seed=(request["seed"] + index) % (2**53),
        n=1,
        batch_size=1,
        image_count=len(uploaded_media.get("images", [])),
        filename_prefix=f"comfyui2api/{task_id}/{index + 1:02d}",
    )
    values.update(
        {"parameters." + k: v for k, v in request.get("parameters", {}).items()}
    )
    applied = _bind_image_inputs(graph, request, uploaded_media, values)
    output = str(request["output_node_id"])
    if output not in graph:
        raise WorkflowError("图片输出节点不存在")
    needed = _output_dependencies(graph, output)
    return {k: v for k, v in graph.items() if k in needed}, {
        "bindings": applied,
        "output_node_id": output,
        "seed": values["seed"],
    }

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from comfyui2api.core.exceptions import WorkflowError
from comfyui2api.workflows.aspect_ratio import (
    MAX_DIMENSION,
    MIN_DIMENSION,
    RESOLUTION_MEGAPIXELS,
    dimensions_for_aspect,
    nearest_named_ratio,
    parse_ratio,
)
from comfyui2api.workflows.aspect_ratio import (
    STANDARD_ASPECT_RATIOS as ASPECT_RATIOS,
)

EXPECTED_TEMPLATE_SHA256 = (
    "919650761e172756afecb74594126cad60b3f4ec7db25dc4c9b26939aaa3165f"
)
EXPECTED_SOURCE_WORKFLOW_SHA256 = (
    "8160894c23cfbd448e75ea0e2f7197277d5864614d6356cd19bda9f63b234d65"
)
FL2VA_MODEL = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"

EXPECTED_NODE_TYPES = {
    "2": "MiniMaxH3EasyMediaLoader",
    "3": "MiniMaxH3Easy",
    "5": "Power Lora Loader (rgthree)",
    "7": "SaveVideo",
    "8": "PrimitiveStringMultiline",
    "20": "UNETLoader",
    "30": "CLIPLoader",
    "31": "VAELoader",
    "34": "VAELoader",
    "40": "MiniMaxH3EasyModelAdapter",
    "45": "MiniMaxH3TurboLoRA",
    "48": "MiniMaxH3TurboSampler",
    "57": "MiniMaxH3EasyOutput",
    "58": "BasicScheduler",
    "59": "BasicGuider",
    "60": "RandomNoise",
    "61": "SamplerCustomAdvanced",
    "62": "VAEDecode",
    "63": "VAEDecodeAudio",
    "64": "CreateVideo",
    "66": "H3AdaLNLoRAFix",
}

DEFAULT_VIDEO_RESOLUTIONS = (
    "360P",
    "416P",
    "480P",
    "540P",
    "640P",
    "720P",
    "768P",
    "832P",
    "928P",
    "1024P",
    "1080P",
)

MIN_SECONDS = 1
MAX_SECONDS = 15


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _align(value: float) -> int:
    return max(MIN_DIMENSION, int(round(float(value) / 32.0) * 32))


def normalize_ratio(value: Any, *, allow_custom_ratio: bool = False) -> str:
    ratio = str(value or "16:9").strip()
    if ratio == "adaptive":
        raise WorkflowError("当前 MiniMax H3 图需要明确画面比例，暂不支持 adaptive")
    if ratio == "auto" or ratio in ASPECT_RATIOS:
        return ratio
    if allow_custom_ratio and parse_ratio(ratio) is not None:
        return ratio
    raise WorkflowError("画面比例只支持：" + "、".join(("auto", *ASPECT_RATIOS)))


def normalize_resolution(value: Any) -> str:
    resolution = str(value or "480P").strip().upper()
    if resolution == "CUSTOM":
        return "custom"
    if resolution not in RESOLUTION_MEGAPIXELS:
        raise WorkflowError(
            "分辨率只支持：" + "、".join((*RESOLUTION_MEGAPIXELS, "custom"))
        )
    return resolution


def resolve_dimensions(
    resolution: Any,
    ratio: Any,
    width: Any = None,
    height: Any = None,
    *,
    allow_custom_ratio: bool = False,
    fallback_ratio: str = "16:9",
) -> tuple[str, str, int, int]:
    normalized_resolution = normalize_resolution(resolution)
    normalized_ratio = normalize_ratio(ratio, allow_custom_ratio=allow_custom_ratio)
    effective_ratio = fallback_ratio if normalized_ratio == "auto" else normalized_ratio
    ratio_pair = (
        ASPECT_RATIOS.get(effective_ratio)
        or parse_ratio(effective_ratio)
        or ASPECT_RATIOS["16:9"]
    )
    ratio_w, ratio_h = ratio_pair
    if normalized_resolution == "custom":
        raw_width = 864 if width is None else width
        raw_height = 480 if height is None else height
        try:
            resolved_width = _align(float(raw_width))
            resolved_height = _align(float(raw_height))
        except (TypeError, ValueError) as exc:
            raise WorkflowError("custom 分辨率需要有效的 width 和 height") from exc
    else:
        megapixels = RESOLUTION_MEGAPIXELS[normalized_resolution]
        total_pixels = megapixels * 1024 * 1024
        resolved_width, resolved_height = dimensions_for_aspect(
            ratio_w,
            ratio_h,
            total_pixels,
            min_dim=MIN_DIMENSION,
            max_dim=MAX_DIMENSION,
            step=32,
        )
    if (
        not MIN_DIMENSION <= resolved_width <= MAX_DIMENSION
        or not MIN_DIMENSION <= resolved_height <= MAX_DIMENSION
    ):
        raise WorkflowError(
            f"输出尺寸必须在 {MIN_DIMENSION} 到 {MAX_DIMENSION} 像素之间"
        )
    return normalized_resolution, normalized_ratio, resolved_width, resolved_height


def normalize_seconds(value: Any) -> int:
    try:
        seconds = float(value if value is not None else 5.0)
    except (TypeError, ValueError) as exc:
        raise WorkflowError("seconds/duration 必须是数字") from exc
    if not seconds.is_integer():
        raise WorkflowError(
            f"视频时长必须是 {MIN_SECONDS} 到 {MAX_SECONDS} 之间的整数秒"
        )
    resolved = int(seconds)
    if not MIN_SECONDS <= resolved <= MAX_SECONDS:
        raise WorkflowError(
            f"视频时长必须在 {MIN_SECONDS} 到 {MAX_SECONDS} 秒之间，每次递增 1 秒"
        )
    return resolved


def normalize_seed(value: Any) -> int:
    try:
        seed = int(value)
    except (TypeError, ValueError) as exc:
        raise WorkflowError("seed 必须是整数") from exc
    if not 0 <= seed <= 2**53 - 1:
        raise WorkflowError("seed 必须在 0 到 2^53-1 之间")
    return seed


def _load_template(template_path: Path) -> dict[str, Any]:
    if not template_path.is_file():
        raise WorkflowError(f"找不到冻结的 当前 API 模板：{template_path}")
    actual_hash = _sha256(template_path)
    if actual_hash != EXPECTED_TEMPLATE_SHA256:
        raise WorkflowError(
            "当前 API 模板 hash 不匹配；请恢复 workflow/API模板.json，避免误用旧 Windmill 图"
        )
    try:
        graph = json.loads(template_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowError("冻结的 当前 API 模板不是有效 JSON") from exc
    if set(graph) != set(EXPECTED_NODE_TYPES):
        raise WorkflowError("冻结的 当前 API 图节点集合发生变化")
    for node_id, class_type in EXPECTED_NODE_TYPES.items():
        node = graph.get(node_id)
        if (
            not isinstance(node, dict)
            or node.get("class_type") != class_type
            or not isinstance(node.get("inputs"), dict)
        ):
            raise WorkflowError(
                f"当前 API 图节点 {node_id} 的 class_type 或 inputs 不匹配"
            )
    source_workflow = template_path.parent / "原始工作流.json"
    if (
        not source_workflow.is_file()
        or _sha256(source_workflow) != EXPECTED_SOURCE_WORKFLOW_SHA256
    ):
        raise WorkflowError(
            "原始 ComfyUI 工作流缺失或 hash 不匹配，不能确认首尾帧节点选项来源"
        )
    return graph


def normalize_generation_mode(
    value: Any, uploaded_media: dict[str, list[dict[str, str]]]
) -> str:
    counts = {
        key: len(uploaded_media.get(key, [])) for key in ("images", "videos", "audios")
    }
    raw = value
    if isinstance(raw, list):
        mode = "reference"
    else:
        mode = str(raw or "").strip().lower()
    aliases = {
        "text": "image",
        "singleimage": "image",
        "startendrequired": "image",
        "endframeoptional": "image",
        "startframeoptional": "image",
        "image": "image",
        "reference": "reference",
    }
    if mode:
        if mode not in aliases:
            raise WorkflowError("mode 只支持 image、reference 或 Toonflow 的首尾帧模式")
        return aliases[mode]
    if counts["videos"] or counts["audios"] or counts["images"] > 2:
        return "reference"
    return "image"


def _require_media(mode: str, uploaded_media: dict[str, list[dict[str, str]]]) -> None:
    counts = {
        key: len(uploaded_media.get(key, [])) for key in ("images", "videos", "audios")
    }
    if mode == "image":
        if counts["images"] > 2:
            raise WorkflowError("首尾帧模式最多支持 2 张图片")
        if counts["videos"] or counts["audios"]:
            raise WorkflowError("首尾帧模式不能同时传入参考视频或参考音频")
        return
    if counts["images"] > 9 or counts["videos"] > 3 or counts["audios"] > 3:
        raise WorkflowError(
            "当前 H3 reference 图最多支持 9 张参考图、3 个参考视频和 3 段参考音频"
        )
    if sum(counts.values()) > 15:
        raise WorkflowError("当前 H3 reference 图最多支持 15 个参考素材")
    if sum(counts.values()) == 0:
        raise WorkflowError("参考模式至少需要提供一个参考素材")


def _media_state(mode: str, uploaded_media: dict[str, list[dict[str, str]]]) -> str:
    _require_media(mode, uploaded_media)
    value = {
        "images": [
            {"filename": item["filename"]} for item in uploaded_media.get("images", [])
        ],
        "audios": [
            {"filename": item["filename"]} for item in uploaded_media.get("audios", [])
        ],
        "videos": [
            {"filename": item["filename"]} for item in uploaded_media.get("videos", [])
        ],
    }
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _sampling_profile(value: Any) -> str:
    profile = str(value or "h3-larry6").strip().lower()
    aliases = {
        "larry6": "h3-larry6",
        "h3-larry6": "h3-larry6",
        "native25": "h3-native25",
        "h3-native25": "h3-native25",
    }
    if profile not in aliases:
        raise WorkflowError("sampling_profile 只支持 h3-larry6 或 h3-native25")
    return aliases[profile]


def _load_api_graph(api_json: Any) -> dict[str, Any]:
    payload = api_json
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise WorkflowError("ComfyUI API JSON 不是有效 JSON") from exc
    if not isinstance(payload, dict) or not payload:
        raise WorkflowError("ComfyUI API JSON 必须是非空对象")
    graph = copy.deepcopy(payload)
    for node_id, node in graph.items():
        if not isinstance(node_id, str) or not node_id.strip():
            raise WorkflowError("ComfyUI API JSON 的节点 ID 必须是非空字符串")
        if (
            not isinstance(node, dict)
            or not isinstance(node.get("class_type"), str)
            or not node.get("class_type").strip()
        ):
            raise WorkflowError(f"节点 {node_id} 缺少有效的 class_type")
        if not isinstance(node.get("inputs"), dict):
            raise WorkflowError(f"节点 {node_id} 缺少 inputs 对象")
    return graph


def order_custom_combo_inputs(graph: dict[str, Any]) -> None:
    """Let the native canvas populate a CustomCombo's options before selecting one."""
    for node in graph.values():
        if node["class_type"] == "CustomCombo":
            inputs = node["inputs"]
            # The API importer applies widget callbacks in JSON order. Setting
            # option1 after choice resets an otherwise valid selection to index 0.
            for key in ("index", "choice"):
                if key in inputs:
                    inputs[key] = inputs.pop(key)


def _uploaded_filename(item: dict[str, str]) -> str:
    filename = str(item.get("filename") or "").strip()
    if filename:
        return filename
    subfolder = str(item.get("subfolder") or "").strip().strip("/")
    name = str(item.get("name") or "").strip()
    return f"{subfolder}/{name}" if subfolder and name else name


def _binding_annotations(node: Any) -> dict:
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        return {}
    meta = node.get("_meta")
    annotations = meta.get("comfyui2api") if isinstance(meta, dict) else None
    if not isinstance(annotations, dict):
        return {}
    return annotations


def _default_bindings_for_graph(graph: dict[str, Any]) -> list[dict[str, str]]:
    annotated: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    for node_id, node in graph.items():
        annotations = _binding_annotations(node)
        for field, key in annotations.items():
            key_name = str(key or "").strip()
            if key_name and field in node["inputs"] and key_name not in seen_keys:
                seen_keys.add(key_name)
                annotated.append(
                    {"key": key_name, "node_id": str(node_id), "field": str(field)}
                )
    if annotated:
        return annotated
    candidates = [
        ("prompt", "8", "value"),
        ("seed", "60", "noise_seed"),
        ("media_state", "2", "media_state"),
        ("mode", "3", "mode"),
        ("resolution", "3", "resolution"),
        ("ratio", "3", "aspect_ratio"),
        ("width", "3", "width"),
        ("height", "3", "height"),
        ("seconds", "3", "seconds"),
        ("keyframe_role", "3", "keyframe_role"),
        ("ref_image_size", "3", "ref_image_size"),
        ("filename_prefix", "7", "filename_prefix"),
    ]
    return [
        {"key": key, "node_id": node_id, "field": field}
        for key, node_id, field in candidates
        if isinstance(graph.get(node_id), dict)
        and field in graph[node_id].get("inputs", {})
    ]


def _reference_order_json(request: dict[str, Any]) -> str:
    return json.dumps(
        request.get("referenceOrder") or [], ensure_ascii=False, separators=(",", ":")
    )


def _media_binding(key: str, uploaded_media: dict | None):
    kind, _, number = key.partition("_")
    if kind == "input":
        kind, number = number, "1"
    if kind not in {"video", "image", "audio"} or not number.isdigit():
        return NotImplemented
    files = [
        _uploaded_filename(item)
        for item in (uploaded_media or {}).get(kind + "s", [])
        if isinstance(item, dict) and _uploaded_filename(item)
    ]
    if key in {"video_1", "input_video"} and not files:
        raise WorkflowError("当前工作流需要输入视频（video_1）")
    idx = int(number) - 1
    return files[idx] if 0 <= idx < len(files) else None


def _parameter_binding(key: str, request: dict):
    param_key = key.removeprefix("parameters.")
    params = request.get("parameters")
    if isinstance(params, dict) and param_key in params:
        return params[param_key]
    other = request.get("other")
    if isinstance(other, dict) and param_key in other:
        return other[param_key]
    return None


def _extra_binding(key: str, request: dict):
    params = request.get("parameters")
    if isinstance(params, dict) and key in params:
        return params[key]
    if key in request:
        return request[key]
    other = request.get("other")
    if isinstance(other, dict) and key in other:
        return other[key]
    return None


def _binding_value(
    key: str,
    *,
    request: dict[str, Any],
    prompt: str,
    seconds: int,
    resolution: str,
    ratio: str,
    width: int,
    height: int,
    seed: int,
    generation_mode: str,
    media_state: str,
    keyframe_role: str,
    task_id: str,
    uploaded_media: dict[str, list[dict[str, str]]] | None = None,
) -> Any:
    media_value = _media_binding(key, uploaded_media)
    if media_value is not NotImplemented:
        return media_value

    if key.startswith("parameters."):
        return _parameter_binding(key, request)

    values: dict[str, Any] = {
        "prompt": prompt,
        "seed": seed,
        "seconds": seconds,
        "duration": seconds,
        "resolution": resolution,
        "ratio": ratio,
        "aspect_ratio": ratio,
        "width": width,
        "height": height,
        "mode": generation_mode,
        "media_state": media_state,
        "reference_order": _reference_order_json(request),
        "filename_prefix": f"media-gateway/{task_id}",
        "keyframe_role": keyframe_role,
        "ref_image_size": str(request.get("ref_image_size") or "match"),
        "generate_audio": request.get("generate_audio", True),
        "sampling_profile": str(
            request.get("sampling_profile")
            or request.get("acceleration")
            or "h3-larry6"
        ),
        "acceleration": str(
            request.get("acceleration")
            or request.get("sampling_profile")
            or "h3-larry6"
        ),
        "fps": 24,
    }
    if key in values:
        return values[key]
    return _extra_binding(key, request)


def _binding_target(graph: dict, index: int, binding: Any) -> tuple[str, dict, str]:
    if not isinstance(binding, dict):
        raise WorkflowError(f"第 {index + 1} 个输入绑定必须是对象")
    key = str(binding.get("key") or "").strip()
    node_id = str(binding.get("node_id") or binding.get("nodeId") or "").strip()
    field = str(binding.get("field") or "").strip()
    if not key or not node_id or not field:
        raise WorkflowError("输入绑定必须包含 key、node_id 和 field")
    node = graph.get(node_id)
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        raise WorkflowError(f"输入绑定节点不存在：{node_id}")
    if field not in node["inputs"]:
        raise WorkflowError(f"输入绑定字段不存在：{node_id}.{field}")
    return key, node, field


def _apply_input_bindings(
    graph: dict[str, Any],
    bindings: Any,
    *,
    request: dict[str, Any],
    prompt: str,
    seconds: int,
    resolution: str,
    ratio: str,
    width: int,
    height: int,
    seed: int,
    generation_mode: str,
    media_state: str,
    keyframe_role: str,
    task_id: str,
    uploaded_media: dict[str, list[dict[str, str]]] | None = None,
) -> None:
    if isinstance(bindings, str):
        try:
            bindings = json.loads(bindings)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise WorkflowError("工作流输入绑定不是有效 JSON") from exc
    if bindings is None:
        bindings = _default_bindings_for_graph(graph)
    if not isinstance(bindings, list):
        raise WorkflowError("工作流输入绑定必须是数组")
    for index, binding in enumerate(bindings):
        key, node, field = _binding_target(graph, index, binding)
        value = _binding_value(
            key,
            request=request,
            prompt=prompt,
            seconds=seconds,
            resolution=resolution,
            ratio=ratio,
            width=width,
            height=height,
            seed=seed,
            generation_mode=generation_mode,
            media_state=media_state,
            keyframe_role=keyframe_role,
            task_id=task_id,
            uploaded_media=uploaded_media,
        )
        if value is not None:
            node["inputs"][field] = value


def _normalize_h3_easy_nodes(
    graph: dict[str, Any],
    *,
    resolution: str,
    ratio: str,
    width: int,
    height: int,
) -> None:
    """Keep MiniMaxH3Easy combo inputs valid when auto-ratio resolves a non-preset aspect."""
    h3_ratio = (
        ratio
        if ratio in ASPECT_RATIOS
        else nearest_named_ratio(width, height, ASPECT_RATIOS)
    )
    h3_resolution = (
        resolution
        if (
            resolution == "custom"
            or (ratio in ASPECT_RATIOS and resolution in DEFAULT_VIDEO_RESOLUTIONS)
        )
        else "custom"
    )
    for node in graph.values():
        if not isinstance(node, dict) or node.get("class_type") != "MiniMaxH3Easy":
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for field, value in (
            ("aspect_ratio", h3_ratio),
            ("resolution", h3_resolution),
            ("width", width),
            ("height", height),
        ):
            if field in inputs:
                inputs[field] = value


def _is_h3_graph(graph: dict[str, Any]) -> bool:
    return (
        isinstance(graph.get("2"), dict)
        and graph.get("2", {}).get("class_type") == "MiniMaxH3EasyMediaLoader"
        and isinstance(graph.get("3"), dict)
        and graph.get("3", {}).get("class_type") == "MiniMaxH3Easy"
        and isinstance(graph.get("8"), dict)
        and graph.get("8", {}).get("class_type") == "PrimitiveStringMultiline"
    )


def _require_h3_visual(mode: str, media_state: str) -> None:
    if mode != "reference":
        return
    parsed = json.loads(media_state)
    if not parsed.get("images") and not parsed.get("videos"):
        raise WorkflowError("当前 MiniMax H3 图至少需要一张参考图或一个参考视频")


def _configure_h3_conditioning(graph: dict, generation_mode: str) -> None:
    if isinstance(graph.get("40"), dict):
        if generation_mode == "image":
            graph["13"] = {
                "class_type": "UNETLoader",
                "inputs": {"unet_name": FL2VA_MODEL, "weight_dtype": "default"},
            }
            graph["40"]["inputs"]["fl2va_model"] = ["13", 0]
            graph["40"]["inputs"].pop("ref2va_model", None)
        else:
            graph["40"]["inputs"]["ref2va_model"] = ["20", 0]
            graph["40"]["inputs"].pop("fl2va_model", None)


def _configure_h3_sampler(graph: dict, profile: str) -> None:
    if profile == "h3-larry6":
        if isinstance(graph.get("58"), dict):
            graph["58"]["inputs"]["steps"] = 6
    else:
        graph.pop("45", None)
        if isinstance(graph.get("5"), dict):
            graph["5"]["inputs"]["model"] = ["3", 0]
        graph["48"] = {
            "class_type": "KSamplerSelect",
            "inputs": {"sampler_name": "res_multistep"},
        }
        if isinstance(graph.get("58"), dict):
            graph["58"]["inputs"]["steps"] = 25


def _apply_h3_compatibility(
    graph: dict[str, Any],
    *,
    request: dict[str, Any],
    prompt: str,
    profile: str,
    seconds: int,
    resolution: str,
    ratio: str,
    width: int,
    height: int,
    seed: int,
    generation_mode: str,
    media_state: str,
    keyframe_role: str,
    task_id: str,
) -> None:
    _require_h3_visual(generation_mode, media_state)
    if isinstance(graph.get("2"), dict):
        graph["2"]["inputs"]["media_state"] = media_state
    if isinstance(graph.get("3"), dict):
        graph["3"]["inputs"].update(
            {
                "mode": generation_mode,
                "width": width,
                "height": height,
                "seconds": seconds,
                "advanced": True,
                "fps": 24,
                "keyframe_role": keyframe_role,
                "ref_image_size": str(request.get("ref_image_size") or "match"),
                "reference_mention_mode": "index",
                "prompt_optimizer_settings": False,
                "prompt_optimizer_scene_guide": "none",
            }
        )
        _normalize_h3_easy_nodes(
            graph, resolution=resolution, ratio=ratio, width=width, height=height
        )
    if isinstance(graph.get("8"), dict):
        graph["8"]["inputs"]["value"] = prompt
    if isinstance(graph.get("60"), dict):
        graph["60"]["inputs"]["noise_seed"] = seed
    output_node_id = str(request.get("output_node_id") or "7")
    output_node = graph.get(output_node_id) or graph.get("7")
    if (
        isinstance(output_node, dict)
        and isinstance(output_node.get("inputs"), dict)
        and "filename_prefix" in output_node["inputs"]
    ):
        output_node["inputs"]["filename_prefix"] = f"media-gateway/{task_id}"

    _configure_h3_conditioning(graph, generation_mode)
    _configure_h3_sampler(graph, profile)


def _graph_dimensions(request: dict) -> tuple[str, str, int, int]:
    fallback_ratio = str(request.get("fallback_ratio") or "16:9")
    if (
        request.get("requested_ratio") == "auto"
        and request.get("ratio_resolved")
        and request.get("width")
        and request.get("height")
    ):
        resolution = normalize_resolution(request.get("resolution"))
        ratio = normalize_ratio(request.get("ratio"), allow_custom_ratio=True)
        width = _align(float(request["width"]))
        height = _align(float(request["height"]))
    else:
        resolution, ratio, width, height = resolve_dimensions(
            request.get("resolution"),
            request.get("ratio"),
            request.get("width"),
            request.get("height"),
            allow_custom_ratio=bool(request.get("requested_ratio") == "auto"),
            fallback_ratio=fallback_ratio,
        )
        if ratio == "auto":
            ratio = fallback_ratio if fallback_ratio in ASPECT_RATIOS else "16:9"
    return resolution, ratio, width, height


def build_graph(
    template_path: Path,
    *,
    request: dict[str, Any],
    uploaded_media: dict[str, list[dict[str, str]]],
    task_id: str,
    api_json: Any = None,
    input_bindings: Any = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build a ComfyUI API graph from pasted JSON or the legacy frozen template."""
    custom_api_json = api_json not in (None, "")
    graph = (
        _load_api_graph(api_json) if custom_api_json else _load_template(template_path)
    )
    prompt = str(request.get("prompt") or "").strip()
    if not prompt:
        raise WorkflowError("提示词不能为空")
    profile = _sampling_profile(
        request.get("acceleration") or request.get("sampling_profile")
    )
    seconds = normalize_seconds(request.get("seconds"))
    resolution, ratio, width, height = _graph_dimensions(request)
    seed = normalize_seed(request.get("seed"))
    generation_mode = normalize_generation_mode(request.get("mode"), uploaded_media)
    media_state = _media_state(generation_mode, uploaded_media)
    keyframe_role = str(request.get("keyframe_role") or "first").strip().lower()
    if keyframe_role not in {"first", "last"}:
        raise WorkflowError("keyframe_role 只支持 first 或 last")

    if custom_api_json:
        _apply_input_bindings(
            graph,
            input_bindings
            if input_bindings is not None
            else request.get("workflow_input_bindings"),
            request=request,
            prompt=prompt,
            seconds=seconds,
            resolution=resolution,
            ratio=ratio,
            width=width,
            height=height,
            seed=seed,
            generation_mode=generation_mode,
            media_state=media_state,
            keyframe_role=keyframe_role,
            task_id=task_id,
            uploaded_media=uploaded_media,
        )
        _normalize_h3_easy_nodes(
            graph,
            resolution=resolution,
            ratio=ratio,
            width=width,
            height=height,
        )
    if _is_h3_graph(graph):
        _apply_h3_compatibility(
            graph,
            request=request,
            prompt=prompt,
            profile=profile,
            seconds=seconds,
            resolution=resolution,
            ratio=ratio,
            width=width,
            height=height,
            seed=seed,
            generation_mode=generation_mode,
            media_state=media_state,
            keyframe_role=keyframe_role,
            task_id=task_id,
        )
    elif not custom_api_json:
        raise WorkflowError("无法识别旧版 ComfyUI 工作流")

    graph_json = json.dumps(
        graph, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    output_node_id = str(request.get("output_node_id") or "7")
    metadata = {
        "template_sha256": None if custom_api_json else EXPECTED_TEMPLATE_SHA256,
        "api_json_sha256": hashlib.sha256(graph_json.encode("utf-8")).hexdigest(),
        "source_workflow_sha256": None
        if custom_api_json
        else EXPECTED_SOURCE_WORKFLOW_SHA256,
        "mode": generation_mode,
        "keyframe_role": keyframe_role,
        "profile": profile,
        "seconds": seconds,
        "resolution": resolution,
        "ratio": ratio,
        "width": width,
        "height": height,
        "seed": seed,
        "output_node_id": output_node_id,
        "media_state": json.loads(media_state),
        "workflow_source": "api_json" if custom_api_json else "frozen_template",
    }
    return graph, metadata

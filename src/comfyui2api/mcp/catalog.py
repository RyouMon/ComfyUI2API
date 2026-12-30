from __future__ import annotations

from typing import Any

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)


DEFAULT_PROTOCOL_VERSION = "2025-06-18"


SERVER_VERSION = "1.0.0"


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


SUPPORTED_PROTOCOL_VERSION_LATEST = SUPPORTED_PROTOCOL_VERSIONS[0]

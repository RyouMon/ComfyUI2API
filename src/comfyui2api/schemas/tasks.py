from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from comfyui2api.schemas.common import (
    ContractModel,
    ErrorInfo,
    MediaKind,
    ModelId,
    Seed,
    TaskStage,
    TaskStatus,
)
from comfyui2api.schemas.images import ImageGenerationRequest
from comfyui2api.schemas.videos import VideoGenerationRequest


class OutputAsset(ContractModel):
    id: str
    type: MediaKind
    role: Literal["primary", "auxiliary"] = Field(default="primary", description="primary 为请求的主产物；auxiliary 可为尾帧、独立音轨等工作流附加产物。")
    url: str = Field(description="稳定的网关地址 /v1/tasks/{task_id}/outputs/{output_id}，需同样鉴权。由配置的公共 Base URL 生成；不泄露 ComfyUI 路径。前端可鉴权 fetch 后用 Blob 预览。")
    mime_type: str
    filename: str
    width: int | None = None
    height: int | None = None
    duration: float | None = None
    seed: Seed | None = None
    size_bytes: int | None = None


class Cancellation(ContractModel):
    requested_at: datetime
    reason: str | None = None
    status: Literal["pending", "confirmed", "failed"]
    error: ErrorInfo | None = None


class Task(ContractModel):
    id: str = Field(description="不可变任务 ID，图片和视频共用命名空间；新任务建议 tsk_ 前缀。客户端将 ID 作为不透明字符串。")
    object: Literal["generation.task"] = "generation.task"
    type: Literal["image", "video"]
    model: ModelId
    status: TaskStatus
    stage: TaskStage
    progress: float | None = Field(default=None, ge=0, le=100, description="可得时报告百分比；无法确定时 null，不能用假进度承诺完成时间。")
    version: int = Field(ge=1, description="同一任务每次变更递增。客户端不得用较旧版本覆盖较新结果，也不得把不同 task_id 的响应写入同一消息。")
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    outputs: list[OutputAsset] = Field(default_factory=list, description="统一产物列表。取消或失败也可以保留已完成的部分产物，不能丢失已有结果。")
    error: ErrorInfo | None = None
    cancellation: Cancellation | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class TaskList(ContractModel):
    object: Literal["list"] = "list"
    data: list[Task]
    next_cursor: str | None = Field(default=None, description="不透明游标，固定 created_at/id 倒序边界。继续请求必须保留原筛选条件，避免新增任务导致翻页重复或遗漏。")
    has_more: bool


class CancelRequest(ContractModel):
    reason: str | None = Field(default=None, max_length=500)


class RetryRequest(ContractModel):
    refresh_media_understanding: bool = Field(
        default=False,
        description="是否忽略缓存与已有理解结果，强制重新理解全部素材并重新执行 Context IR。默认 false，直接从失败断点继续生成。",
    )


class InputAsset(ContractModel):
    id: str
    type: MediaKind
    name: str | None = None
    role: str
    content_index: int | None = Field(default=None, ge=0, description="视频 content 原数组的 0 基索引；图片请求不适用时 null。")
    reference_index: int = Field(ge=1, description="同类型素材的 1 基引用序号。准备阶段固定，IR 不可重排后改变含义。")
    url: str = Field(description="持久化后的网关素材地址 /v1/tasks/{task_id}/inputs/{input_id}，需鉴权，供预览和重新生成复用。")
    mime_type: str


class NormalizedRequest(ContractModel):
    model: ModelId
    type: Literal["image", "video"]
    prompt: str = Field(description="解析和编排后最终提交工作流的提示词；直通模型保持原文。")
    negative_prompt: str | None = None
    workflow_id: str
    mode: str
    seed: Seed
    width: int
    height: int
    ratio: str
    resolution: str
    duration: int | None = None
    n: int | None = None
    generate_audio: bool | None = None
    sampling_profile: str | None = None
    ref_image_size: str | None = None
    output_format: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class MediaObservation(ContractModel):
    input_id: str
    status: Literal["pending", "completed", "skipped", "failed"]
    summary: str | None = None
    limitations: list[str] = Field(default_factory=list, description="例如视频为抽帧网格观察；尚未实现音频理解时明确 skipped，不以频谱冒充内容理解。")
    cached: bool | None = Field(default=None, description="是否直接复用了素材理解缓存。")


class ContextIRResult(ContractModel):
    enabled: bool
    status: Literal["disabled", "pending", "running", "completed", "failed"]
    original_prompt: str
    revised_prompt: str | None = Field(default=None, description="IR 最终输出提示词，借鉴 MiniMax revised_prompt 的可观测性；不是模型隐式思维链。")
    selected_workflow_id: str | None = None
    media_observations: list[MediaObservation] = Field(default_factory=list)
    reference_plan: list[dict[str, Any]] = Field(default_factory=list, description="公开的素材角色及用途编排结果。")
    notes: str | None = Field(default=None, description="公开执行说明，不要求或暴露隐藏推理。")


class TraceStep(ContractModel):
    stage: str
    status: Literal["pending", "running", "completed", "skipped", "failed"]
    started_at: datetime | None = None
    finished_at: datetime | None = None
    input: dict[str, Any] = Field(default_factory=dict, description="已脱敏的阶段输入；不返回凭据、鉴权头、宿主机路径或私有服务配置。")
    output: dict[str, Any] = Field(default_factory=dict, description="阶段可观察结果，如字段映射、ComfyUI prompt_id、执行状态；不是隐式推理。")
    error: ErrorInfo | None = None


class TaskDetails(ContractModel):
    task: Task
    original_request: ImageGenerationRequest | VideoGenerationRequest = Field(description="接受时的原始参数和文本；媒体内容可大，轮询不要反复请求该接口。界面重新生成时用 inputs 的持久化地址替换易失 URL/data URI。")
    inputs: list[InputAsset] = Field(default_factory=list)
    normalized_request: NormalizedRequest | None = Field(default=None, description="尚未完成准备或 IR 时可以为 null。")
    context_ir: ContextIRResult
    steps: list[TraceStep] = Field(default_factory=list)

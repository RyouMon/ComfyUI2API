from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


NonBlank = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, pattern=r"\S")]
ModelId = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")]
Seed = Annotated[int, Field(strict=True, ge=0, le=9007199254740991)]
Ratio = Annotated[str, StringConstraints(pattern=r"^(auto|[1-9][0-9]*:[1-9][0-9]*)$")]
VideoMode = Literal["text", "first_frame", "last_frame", "first_last_frame", "reference"]
TaskStatus = Literal["queued", "running", "cancelling", "completed", "failed", "cancelled"]
TaskStage = Literal["queued", "preparing_inputs", "understanding_media", "writing_prompt", "preparing_workflow", "waiting_for_backend", "submission_unknown", "generating", "saving_outputs", "finished"]
MediaKind = Literal["image", "video", "audio"]


class ImageSource(ContractModel):
    url: Annotated[str, StringConstraints(pattern=r"^(https?://\S+|data:image/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/]+={0,2})$")] = Field(description="网关可访问的 HTTP(S) URL 或完整 image data URI。允许网关可达的本地 HTTP 服务；不接受客户端磁盘路径、file:// 或裸 Base64。")
    name: str | None = Field(default=None, max_length=256, description="可选素材名称，用于界面显示和 Context IR 识别；不作为唯一标识。")


class VideoSource(ContractModel):
    url: Annotated[str, StringConstraints(pattern=r"^(https?://\S+|data:video/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/]+={0,2})$")]
    name: str | None = Field(default=None, max_length=256)


class AudioSource(ContractModel):
    url: Annotated[str, StringConstraints(pattern=r"^(https?://\S+|data:audio/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/]+={0,2})$")]
    name: str | None = Field(default=None, max_length=256)


class TextContent(ContractModel):
    type: Literal["text"]
    text: NonBlank = Field(description="整条请求恰好一项 text。直通模型原样转交文本；IR 模型将其视为创作意图。不给文本附加 --ratio 一类隐式参数。")


class ImageContent(ContractModel):
    type: Literal["image_url"]
    image_url: ImageSource
    role: Literal["first_frame", "last_frame", "reference_image"] = Field(description="角色必须明确；不靠文件名猜测首尾帧。")


class VideoContent(ContractModel):
    type: Literal["video_url"]
    video_url: VideoSource
    role: Literal["reference_video"]


class AudioContent(ContractModel):
    type: Literal["audio_url"]
    audio_url: AudioSource
    role: Literal["reference_audio"]


VideoContentItem = Annotated[TextContent | ImageContent | VideoContent | AudioContent, Field(discriminator="type")]


class GenerationRequest(ContractModel):
    model: ModelId = Field(description="ComfyUI2API 已启用的模型 ID，来自 GET /v1/models。模型决定 Context IR 开关、使用的 LLM、技能和可用工作流。")
    context_ir: bool | None = Field(default=None, description="是否执行 Context IR；省略时默认使用管理台已配置的 LLM，传 false 可直接把提示词交给工作流。")
    refresh_media_understanding: bool | None = Field(default=None, description="是否忽略素材理解缓存，强制重新理解本次请求的全部参考素材并更新缓存。省略或传 false 时自动复用未变化素材的历史理解缓存。")
    ratio: Ratio | None = Field(default=None, description="比例；可选值与默认值来自模型 capabilities.ratios。传 auto 时优先保持参考图/视频的原始比例，纯文本时自动决定或回退模型默认比例。与明确 width/height 互斥。")
    resolution: str | None = Field(default=None, description="模型声明的分辨率/面积档位；图片和视频分别使用各自模型的选项。custom 表示显式宽高。省略则取模型默认值，不静默降级。")
    width: Annotated[int, Field(strict=True, gt=0)] | None = Field(default=None, description="自定义像素宽。必须和 height 一起提供，并设置 resolution=custom、省略 ratio。范围和对齐步长由模型声明。")
    height: Annotated[int, Field(strict=True, gt=0)] | None = Field(default=None, description="自定义像素高；规则同 width。")
    seed: Seed | None = Field(default=None, description="省略时随机；允许 0，最大 2^53−1，保证浏览器整数精度。实际值保存在任务详情和输出中。")
    workflow_id: str | None = Field(default=None, min_length=1, max_length=120, description="可选，必须是所选模型公开的已启用工作流 ID。IR 开启时省略可由 IR 选择；明确指定后 IR 不得改选。关闭 IR 的模型只能有一个工作流。")
    parameters: dict[str, Any] = Field(default_factory=dict, description="仅用于模型声明的扩展参数。按 GET /v1/models/{id} 返回的 parameters_schema 校验；未声明的 key 拒绝 422。不能覆盖标准字段、ComfyUI 地址、凭据、节点 ID 或原始工作流 JSON。")
    metadata: dict[str, str] = Field(default_factory=dict, max_length=16, description="客户端关联信息，原样返回。建议 client_id、session_id、message_id；键最多 64 字符，值最多 512 字符。只用于关联与筛选，不作为权限依据。")

    @model_validator(mode="after")
    def validate_dimensions(self):
        has_dimensions = self.width is not None or self.height is not None
        if has_dimensions:
            if self.width is None or self.height is None:
                raise ValueError("width 和 height 必须同时提供")
            if self.resolution != "custom" or self.ratio is not None:
                raise ValueError("自定义宽高要求 resolution=custom 且不传 ratio")
        elif self.resolution == "custom":
            raise ValueError("resolution=custom 要求同时提供 width 和 height")
        if any(not k or len(k) > 64 or len(v) > 512 for k, v in self.metadata.items()):
            raise ValueError("metadata 键必须为 1–64 字符，值最多 512 字符")
        return self


class ImageGenerationRequest(GenerationRequest):
    prompt: NonBlank = Field(description="创作提示词或自然语言意图，取决于模型是否开启 Context IR。")
    negative_prompt: str | None = Field(default=None, description="可选反向提示词，仅声明支持的模型可以接收；不支持时返回 422。")
    images: list[ImageSource] = Field(default_factory=list, description="有序参考图片。空列表为文生图；非空为参考图生成；带 mask 为局部重绘。数量上限来自模型配置。")
    mask: ImageSource | None = Field(default=None, description="可选蒙版。仅支持 inpaint 的模型可用，且 images 必须恰好一张；白色=重绘、黑色=保留，与原图同尺寸。适配器负责转换为工作流需要的蒙版形式。")
    n: Annotated[int, Field(strict=True, ge=1)] = Field(default=1, description="期望输出的准确图片数量，最大值由模型声明。不能把供应商 max_images 当成精确 n。任务 completed 必须恰好有 n 个主图片结果；部分失败时保留已有产物并返回 failed。")
    output_format: Literal["png", "jpeg", "webp"] | None = Field(default=None, description="仅可选择模型已声明的输出格式；省略使用模型默认值，不支持的格式返回 422。")

    @model_validator(mode="after")
    def validate_mask(self):
        if self.mask is not None and len(self.images) != 1:
            raise ValueError("mask 要求 images 恰好一张")
        return self


class VideoGenerationRequest(GenerationRequest):
    content: list[VideoContentItem] = Field(min_length=1, description="恰好一项 text，加上按用户顺序排列的图片/视频/音频。借鉴方舟和 MiniMax 的 content+role；保持全局顺序和各类型序号，取代 images/videos/audios 与 referenceOrder 的多份冗余表示。")
    mode: VideoMode | None = Field(default=None, description="可省略，由素材 role 确定 text/first_frame/last_frame/first_last_frame/reference。显式值必须与内容一致。尾帧单独生成保留；是否支持由模型声明。")
    duration: Annotated[int, Field(strict=True, ge=1)] | None = Field(default=None, description="整数秒；省略使用模型默认值。当前 H3 模型为 1–15 秒、步长 1，包含 1 秒；通用协议不把 15 秒写死为所有模型上限。")
    generate_audio: bool | None = Field(default=None, description="是否输出音频。省略使用模型默认值；固定带音频的工作流传 false 应返回 422，不能静默忽略。")
    sampling_profile: str | None = Field(default=None, description="保留现有采样方案能力，例如 h3-larry6、h3-native25。可选值与默认值来自模型，不再接受 acceleration 别名。")
    ref_image_size: Literal["match", "1k", "1.5k", "2k", "original"] | None = Field(default=None, description="保留现有参考图预处理尺寸选项；省略取模型默认值。不得据此推定所有工作流支持。")

    def inferred_mode(self) -> str:
        roles = [item.role for item in self.content if not isinstance(item, TextContent)]
        keyframes = [role for role in roles if role in {"first_frame", "last_frame"}]
        if keyframes:
            return "first_last_frame" if len(keyframes) == 2 else keyframes[0]
        return "reference" if roles else "text"

    @model_validator(mode="after")
    def validate_content(self):
        if sum(isinstance(item, TextContent) for item in self.content) != 1:
            raise ValueError("content 必须恰好包含一项 text")
        roles = [item.role for item in self.content if not isinstance(item, TextContent)]
        if roles.count("first_frame") > 1 or roles.count("last_frame") > 1:
            raise ValueError("首帧和尾帧各最多一张")
        keyframes = any(role in {"first_frame", "last_frame"} for role in roles)
        if keyframes and any(role.startswith("reference_") for role in roles):
            raise ValueError("首尾帧与全能参考不能混用")
        if roles and not keyframes and not any(role in {"reference_image", "reference_video"} for role in roles):
            raise ValueError("全能参考至少需要一张图片或一个视频，不能只有音频")
        if self.mode is not None and self.mode != self.inferred_mode():
            raise ValueError("mode 与 content 中的素材角色不一致")
        return self


class ErrorInfo(ContractModel):
    code: str = Field(description="稳定机器错误码，如 MODEL_CAPABILITY_MISMATCH、IDEMPOTENCY_CONFLICT、CANCEL_NOT_SUPPORTED。")
    message: str
    param: str | None = Field(default=None, description="可选参数路径，如 content.1.role。")
    retryable: bool = Field(default=False, description="是否适合重试同一个操作。创建超时应复用原 Idempotency-Key；重新生成要换新 key。")
    details: list[dict[str, Any]] = Field(default_factory=list)


class ErrorResponse(ContractModel):
    error: ErrorInfo
    request_id: str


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


class IntegerRange(ContractModel):
    min: int
    max: int
    step: int = Field(ge=1)
    default: int


class DimensionsCapability(ContractModel):
    custom: bool
    width: IntegerRange | None = None
    height: IntegerRange | None = None


class ImageCapabilities(ContractModel):
    modes: list[Literal["text", "reference", "inpaint"]]
    ratios: list[Ratio]
    resolutions: list[str]
    dimensions: DimensionsCapability
    max_images: int = Field(ge=0)
    n: IntegerRange
    negative_prompt: bool
    mask: bool
    output_formats: list[Literal["png", "jpeg", "webp"]]
    defaults: dict[str, Any] = Field(description="省略字段的模型默认值；与其他能力字段必须一致。")


class AudioCapability(ContractModel):
    supported: bool
    toggle: bool
    default: bool


class VideoCapabilities(ContractModel):
    modes: list[VideoMode]
    ratios: list[Ratio]
    resolutions: list[str]
    duration: IntegerRange
    dimensions: DimensionsCapability
    max_reference_images: int = Field(ge=0)
    max_reference_videos: int = Field(ge=0)
    max_reference_audios: int = Field(ge=0)
    audio: AudioCapability
    sampling_profiles: list[str]
    ref_image_sizes: list[str]
    defaults: dict[str, Any]


class WorkflowSummary(ContractModel):
    id: str
    name: str
    description: str = ""


class IRCapability(ContractModel):
    provider_id: str | None = None
    provider_name: str | None = None
    llm_model: str | None = None
    enabled: bool
    execution: Literal["online", "local"] | None = Field(default=None, description="由管理员配置，不接受请求方临时传 API Key 或任意 LLM 地址。")
    visual_understanding: bool
    audio_understanding: bool = False


class ModelBase(ContractModel):
    base_model_id: ModelId | None = Field(default=None, description="平台内的生成模型 ID。IR 模型按所选 LLM 展开为独立 API 模型。")
    id: ModelId
    name: str
    description: str
    context_ir: IRCapability
    workflows: list[WorkflowSummary] = Field(min_length=1, description="可用工作流的公开摘要。IR 关闭恰好一个，开启时允许多个。")
    parameters_schema: dict[str, Any] = Field(description="模型扩展参数的 JSON Schema 2020-12，根必须是 object，additionalProperties=false。仅公开已绑定参数，不暴露节点结构与凭据。")


class ImageModel(ModelBase):
    type: Literal["image"]
    capabilities: ImageCapabilities


class VideoModel(ModelBase):
    type: Literal["video"]
    capabilities: VideoCapabilities


ModelDescriptor = Annotated[ImageModel | VideoModel, Field(discriminator="type")]


class ModelList(ContractModel):
    object: Literal["list"] = "list"
    data: list[ModelDescriptor]

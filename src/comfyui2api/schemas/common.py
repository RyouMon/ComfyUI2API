from __future__ import annotations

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


class ErrorInfo(ContractModel):
    code: str = Field(description="稳定机器错误码，如 MODEL_CAPABILITY_MISMATCH、IDEMPOTENCY_CONFLICT、CANCEL_NOT_SUPPORTED。")
    message: str
    param: str | None = Field(default=None, description="可选参数路径，如 content.1.role。")
    retryable: bool = Field(default=False, description="是否适合重试同一个操作。创建超时应复用原 Idempotency-Key；重新生成要换新 key。")
    details: list[dict[str, Any]] = Field(default_factory=list)


class ErrorResponse(ContractModel):
    error: ErrorInfo
    request_id: str

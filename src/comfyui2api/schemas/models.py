from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from comfyui2api.schemas.common import ContractModel, ModelId, Ratio, VideoMode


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

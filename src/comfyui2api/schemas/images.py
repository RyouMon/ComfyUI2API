from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from comfyui2api.schemas.common import GenerationRequest, ImageSource, NonBlank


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

"""Validated settings for Tela's HTTP render endpoints."""
from __future__ import annotations

import hashlib
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


def endpoint_id(instance: dict) -> str:
    return hashlib.sha256(instance["base_url"].rstrip("/").encode()).hexdigest()


ModelName = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\\/:?#\x00-\x1f]+$")]
ProfileKey = Annotated[str, Field(pattern=r"^[\w.-]{1,80}$")]


class RenderOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    steps: int | None = Field(default=None, ge=1, le=200)
    cfg: float | None = Field(default=None, ge=0, le=100)
    prompt_neg: str | None = Field(default=None, min_length=1, max_length=4096, pattern=r"\S")
    sampler: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    audio: Literal["none", "generate"] | None = None


class TelaPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["tela"]
    id: str = Field(default="default", pattern=r"^[\w.-]{1,120}$")
    name: str = Field(default="Tela", min_length=1, max_length=120)
    enabled: Literal[True] = True
    backend_id: str = Field(min_length=1)
    upstream_model: ModelName
    mode_models: dict[Literal["text", "first", "last", "first_last", "reference"], ModelName] = Field(default_factory=dict)
    sampling_profiles: dict[ProfileKey, RenderOptions] = Field(default_factory=lambda: {"tela-default": RenderOptions()})
    default_sampling_profile: str = "tela-default"

    @model_validator(mode="after")
    def check_options(self):
        for name in [self.upstream_model, *self.mode_models.values()]:
            if name.strip() != name or name.lower() in {"default", "tela", ".", ".."}:
                raise ValueError("请明确选择 Tela 权重")
        if self.default_sampling_profile not in self.sampling_profiles:
            raise ValueError("默认采样方案不存在")
        return self


def validate_plan(value, config: dict) -> dict:
    try:
        plan = TelaPlan.model_validate(value)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        raise ValueError(f"Tela 执行方案 {error['loc']} 设置无效，{error['msg']}") from None
    if config.get("role") == "video_upscale" or config.get("auto_chunk"):
        raise ValueError("Tela 暂不支持分片超分")
    if config.get("media_type") == "image":
        _validate_image_options(plan, config.get("generation") or {})
    return plan.model_dump(exclude_none=True)


def _validate_image_options(plan: TelaPlan, generation: dict) -> None:
    if generation.get("mask") or "inpaint" in generation.get("modes", []):
        raise ValueError("Tela 图片暂不支持局部重绘")
    if generation.get("negative_prompt") or any(item.prompt_neg for item in plan.sampling_profiles.values()):
        raise ValueError("Tela 图片暂不支持负面提示词")
    if any(item.audio is not None for item in plan.sampling_profiles.values()):
        raise ValueError("图片方案不支持音频设置")

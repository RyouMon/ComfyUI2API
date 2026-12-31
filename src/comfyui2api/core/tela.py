"""Validated settings for Tela's HTTP render endpoints."""
from __future__ import annotations

import hashlib
import re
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


# Only a model-directory name and explicitly supported native modifiers.
_WEIGHT = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,220}\.safetensors"
_PIXEL = rf"^(?:{_WEIGHT}|relayvsr|seedvr2(?:-3b|-7b)?)(?::x[24])?$"
_LATENT = rf"^{_WEIGHT}(?::[1-9][0-9]{{0,2}}\+[1-9][0-9]{{0,2}})?:(?:x2|size=[1-9][0-9]{{1,3}}x[1-9][0-9]{{1,3}})$"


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

    upscaler: str | None = Field(default=None, pattern=_PIXEL)
    latent_upscaler: str | None = Field(default=None, pattern=_LATENT)
    default_upscale: Literal["off", "upscaler", "latent-upscaler"] | None = None

    @model_validator(mode="after")
    def check_options(self):
        for name in [self.upstream_model, *self.mode_models.values()]:
            if name.strip() != name or name.lower() in {"default", "tela", ".", ".."}:
                raise ValueError("请明确选择 Tela 权重")
        if self.default_sampling_profile not in self.sampling_profiles:
            raise ValueError("默认采样方案不存在")
        if self.default_upscale == "upscaler" and not self.upscaler:
            raise ValueError("请先选择 Upscaler 权重")
        if self.default_upscale == "latent-upscaler" and not self.latent_upscaler:
            raise ValueError("请先配置 Latent Upscaler")
        if self.latent_upscaler:
            _check_latent(self.latent_upscaler, self.sampling_profiles)
        return self


def _check_latent(spec: str, profiles: dict[str, RenderOptions]) -> None:
    split = re.search(r":(\d+)\+(\d+):", spec)
    if split:
        total = sum(map(int, split.groups()))
        if total > 200 or any(p.steps != total for p in profiles.values()):
            raise ValueError("Latent Upscaler 分段步数之和必须等于每个采样方案的采样步数")
    if ":size=" in spec:
        dims = spec.rsplit("=", 1)[1].split("x")
        if any(int(n) > 4096 or int(n) % 32 for n in dims):
            raise ValueError("Latent Upscaler 尺寸须为 32 的倍数且不超过 4096")


def upscale_parameter(plan: dict) -> dict:
    choices = ["off"]
    if plan.get("upscaler"):
        choices.extend(("upscaler", "standalone"))
    if plan.get("latent_upscaler"):
        choices.append("latent-upscaler")
    if len(choices) == 1:
        return {}
    return {"tela_upscale": {
        "type": "string", "enum": choices, "default": plan.get("default_upscale", "off"),
        "description": "upscaler 在生成后放大，latent-upscaler 在采样中放大，standalone 只处理一个已有视频。",
    }}


def validate_plan(value, config: dict) -> dict:
    try:
        plan = TelaPlan.model_validate(value)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        raise ValueError(f"Tela 执行方案 {error['loc']} 设置无效，{error['msg']}") from None
    if config.get("role") == "video_upscale" or config.get("auto_chunk"):
        raise ValueError("Tela 暂不支持分片超分")
    if config.get("media_type") == "image":
        if plan.upscaler or plan.latent_upscaler:
            raise ValueError("视频超分仅可配置在 Tela 视频模型上")
        _validate_image_options(plan, config.get("generation") or {})
    return plan.model_dump(exclude_none=True)


def _validate_image_options(plan: TelaPlan, generation: dict) -> None:
    if generation.get("mask") or "inpaint" in generation.get("modes", []):
        raise ValueError("Tela 图片暂不支持局部重绘")
    if generation.get("negative_prompt") or any(item.prompt_neg for item in plan.sampling_profiles.values()):
        raise ValueError("Tela 图片暂不支持负面提示词")
    if any(item.audio is not None for item in plan.sampling_profiles.values()):
        raise ValueError("图片方案不支持音频设置")

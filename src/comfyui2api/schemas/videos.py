from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from comfyui2api.schemas.common import (
    ContractModel,
    GenerationRequest,
    ImageSource,
    NonBlank,
    VideoMode,
)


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
        if self.mode is not None and self.mode != self.inferred_mode():
            raise ValueError("mode 与 content 中的素材角色不一致")
        return self

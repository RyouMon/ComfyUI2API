from __future__ import annotations

from pathlib import Path
from typing import Any

from comfyui2api.media.storage import externalize_inline_media
from comfyui2api.persistence.admin import AdminRepository
from comfyui2api.persistence.database import AdminPolicy
from comfyui2api.prompting.skills.official import (
    DEFAULT_SYSTEM,
    SKILL_ID,
    public_source,
    read_official,
)
from comfyui2api.prompting.skills.packages import materialize, normalise
from comfyui2api.workflows.capabilities import (
    model_capabilities,
    validate_model_config,
    validate_model_identity,
)


def _capabilities(profile):
    validate_model_identity(profile["id"], profile["config_json"])
    return model_capabilities(profile)


class AdminStore(AdminRepository):
    """Bind the configuration repository to application validation and media services."""

    def __init__(self, path: Path, request_log_max_entries: int = AdminRepository.DEFAULT_REQUEST_LOG_MAX_ENTRIES):
        policy = AdminPolicy(
            skill_id=SKILL_ID, default_system=DEFAULT_SYSTEM,
            official_text=read_official, official_source=public_source,
            normalize_skills=normalise, materialize_skill=materialize,
            validate_model=validate_model_config, model_capabilities=_capabilities,
            externalize_media=externalize_inline_media,
        )
        super().__init__(path, policy, request_log_max_entries)

    def migrate_guides(self) -> None:
        for profile in self.list_video_models():
            if not profile.get("plans") and not profile.get("configuration_error") and not profile["config_json"].get("guide_id"):
                self._create_legacy_guide(profile)

    def _create_legacy_guide(self, profile):
        config = dict(profile.get("config_json") or {})
        prompt_id = profile.get("system_prompt_id")
        prompt = self.get_raw("system_prompts", str(prompt_id)) if prompt_id else None
        guide_id = "minimax-h3" if prompt_id in (None, "system-h3-context-ir") else "legacy-" + str(prompt_id)
        if not self.get("model_guides", guide_id):
            self.upsert("model_guides", {"id": guide_id, "name": guide_id, "description": "从现有视频模型迁移，保留官方 H3 提示词规则", "system_prompt": (prompt or {}).get("content") or DEFAULT_SYSTEM, "skills_json": [s for s in self.list_skills() if s.get("enabled")], "enabled": True})
        config["guide_id"] = guide_id
        self.set_guide(profile["id"], config)

    def get_enabled_skill_text(self) -> str:
        skills = [item for item in self.list_skills() if item.get("enabled")]
        return "\n\n".join(f"## Skill: {item['name']}\n{item['content']}" for item in skills)

    def get_skill_bundle(self, request: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        from comfyui2api.prompting.guides import bundle
        profile = request.get("ir_model_snapshot") or self.get_with_secrets("video_models", str(request.get("base_model_id", request["model"]))) or {}
        _, text, used = bundle(self, profile, request)
        return text, used

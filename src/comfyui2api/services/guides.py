"""Public views of built-in guides and official reference files."""
from comfyui2api.prompting.guides import presets as guide_presets_for_admin
from comfyui2api.prompting.skills.official import SKILL_ID, read_official

__all__ = ["guide_presets_for_admin", "official_text"]


def official_text(skill_id: str, artifact: str) -> str:
    if skill_id != SKILL_ID:
        raise ValueError("技能文件不存在")
    return read_official(artifact)

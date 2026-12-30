"""Model guide skill packages. Plain prompts and skills use SQLite column defaults directly."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from comfyui2api.persistence.json_fields import decode_json, encode_json


def guide_fields(
    payload: dict[str, Any],
    existing: dict[str, Any],
    normalise_skill: Callable[[dict], dict],
) -> dict[str, Any]:
    skills = decode_json(payload.get("skills_json", existing.get("skills_json")), [])
    if not isinstance(skills, list):
        raise ValueError("指南 Skills 必须是数组")
    return {**payload, "skills_json": encode_json([normalise_skill(skill) for skill in skills])}

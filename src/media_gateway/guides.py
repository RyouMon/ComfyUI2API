"""Model-owned instructions. Only the selected guide and mode enter the LLM context."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from typing import Any
from .official_skills import skill_bundle, SKILL_ID

PRESETS = Path(__file__).parent / "assets" / "guides"

def presets() -> list[dict[str, Any]]:
    from .skill_packages import materialize
    from .official_skills import DEFAULT_SYSTEM, read_official
    guides = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(PRESETS.glob("*.json"))]
    guides.insert(0, {"id": "minimax-h3", "name": "MiniMax H3", "description": "官方 H3 Prompt Writing 技能包及可编辑的本地网关适配规则", "enabled": True, "system_prompt": DEFAULT_SYSTEM, "skills_json": [{"id": SKILL_ID, "name": "MiniMax 官方 · H3 Prompt Writing", "enabled": True, "content": read_official("SKILL.md")}]})
    for guide in guides:
        guide["skills_json"] = [materialize(s) for s in guide.get("skills_json", [])]
    return guides

def bundle(admin, model: dict, request: dict) -> tuple[str, str, list[dict]]:
    guide_id = (model.get("config_json") or {}).get("guide_id")
    guide = admin.get("model_guides", str(guide_id)) if guide_id else None
    if not guide or not guide.get("enabled"):
        raise ValueError("启用 Context IR 的模型必须引用已启用的模型指南")
    mode = request.get("generation_mode") or request.get("mode", "text")
    skills = [s for s in guide.get("skills_json", []) if s.get("enabled", True) and
              (not s.get("modes") or mode in s["modes"])]
    text, used = skill_bundle(skills, request)
    for item in used:
        item["guide_id"] = guide_id
    return str(guide.get("system_prompt") or ""), text, used

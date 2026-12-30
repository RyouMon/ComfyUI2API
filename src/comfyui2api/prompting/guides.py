"""Model-owned instructions. Only the selected guide and mode enter the LLM context."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from comfyui2api.core.resources import ASSETS, PACKAGE
from comfyui2api.prompting.skills.official import SKILL_ID
from comfyui2api.prompting.skills.packages import bundle as skill_bundle

PRESETS = ASSETS / "guides"

def presets() -> list[dict[str, Any]]:
    from comfyui2api.prompting.skills.official import DEFAULT_SYSTEM, read_official
    from comfyui2api.prompting.skills.packages import materialize
    guides = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(PRESETS.glob("*.json"))]
    guides.insert(0, {"id": "minimax-h3", "name": "MiniMax H3", "description": "官方 H3 Prompt Writing 技能包及可编辑的本地网关适配规则", "enabled": True, "system_prompt": DEFAULT_SYSTEM, "skills_json": [{"id": SKILL_ID, "name": "MiniMax 官方 · H3 Prompt Writing", "enabled": True, "content": read_official("SKILL.md")}]})
    for guide in guides:
        guide["skills_json"] = [materialize(s) for s in guide.get("skills_json", [])]
        if guide["id"] == "magi-2":
            _add_magi_files(guide["skills_json"][0])
    return guides


def _add_magi_files(skill: dict) -> None:
    """Resolve only the bundled manifest. Saved guides use their editable copies."""
    root = PACKAGE / "prompting" / "magi2" / "upstream"
    modes = {"prompts/t2v.md": "text", "prompts/i2v.md": "first"}
    for item in skill["source"]["files"]:
        path = item["path"]
        content = (root / path).read_text(encoding="utf-8")
        if hashlib.sha256(content.encode()).hexdigest() != item["sha256"]:
            raise ValueError(f"MAGI-2 官方文件完整性校验失败：{path}")
        skill["files"].append({"path": path, "content": content, "include_in_context": path in modes,
                               "modes": [modes[path]] if path in modes else []})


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

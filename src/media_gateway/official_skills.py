from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent / "assets" / "official" / "h3-prompt-writing"
SKILL_ID = "skill-minimax-official-h3-prompt-writing"
DEFAULT_SYSTEM = "根据输入模式和已启用的提示词技能编排视频。遵循技能规定的字段、顺序和语言，保留用户原始对白和画面文字。返回网关要求的 JSON 对象。"
BASE_FIELDS = ("integrated_multimodal_description", "overall_soundscape", "non_diegetic_music")
REF_FIELDS = ("subject_definitions", "summary", "retention_analysis", "detailed_description", "overall_soundscape", "non_diegetic_music")


def manifest() -> dict[str, Any]:
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8-sig"))


def read_official(path: str) -> str:
    item = next((x for x in manifest()["files"] if x["path"] == path), None)
    if item is None:
        raise ValueError("官方技能文件不存在")
    data = (ROOT / path).read_bytes()
    if hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("官方技能文件完整性校验失败")
    return data.decode("utf-8")


def public_source(content: str) -> dict[str, Any]:
    source = manifest()
    source["verified"] = content == read_official("SKILL.md")
    source["files"] = [{**x, "url": f"/admin/skills/{SKILL_ID}/files/{x['path']}"} for x in source["files"]]
    return source


def h3_mode(request: dict[str, Any]) -> str:
    if request.get("mode") == "reference":
        return "Ref2VA"
    images = request.get("images") or []
    if len(images) > 1:
        return "FL2VA"
    if images:
        return "L2VA" if request.get("keyframe_role") == "last" else "I2VA"
    return "T2VA"


def skill_bundle(skills: list[dict[str, Any]], request: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    texts, trace = [], []
    for skill in skills:
        if not skill.get("enabled", True):
            continue
        content = str(skill.get("content") or "")
        item = {"id": skill["id"], "name": skill["name"], "sha256": hashlib.sha256(content.encode()).hexdigest()}
        if skill.get("source"):
            source = skill["source"]
            item.update(source=source, source_url=source.get("url"), provenance=skill.get("provenance"),
                        official=skill.get("provenance") == "official" and source.get("sha256") == item["sha256"])
        text = f"## Skill: {skill['name']}\n{content}"
        if skill["id"] == SKILL_ID:
            mode = h3_mode(request)
            paths = ["SKILL.md", "references/base-en.txt"]
            if mode == "Ref2VA":
                paths.append("references/ref-en.txt")
            for path in paths[1:]:
                text += f"\n\n## Official file: {path}\n" + read_official(path)
            source = manifest()
            item.update(repository=source["repository"], commit=source["commit"], source_url=source["source_url"],
                        official=content == read_official("SKILL.md"), mode=mode,
                        files=[x for x in source["files"] if x["path"] in paths])
            text += (f"\n\n## Gateway adapter rules (local, not part of the official skill)\n"
                     f"Selected input mode: {mode}. Requested duration: {request.get('seconds')} seconds. "
                     "Apply the selected mode's format, not the other mode's examples. "
                     "The local workflow supports 1–15 seconds; for 1–3 seconds use one small continuous action in one shot, "
                     "without extending to the official guide's 4-second suggested minimum. "
                     "All official rewrite fields are English; preserve dialogue/lyrics/visible text in their original language. "
                     "Wrap the final complete prompt in the gateway JSON prompt string; workflow_id, references and notes stay outside it.")
        texts.append(text)
        trace.append(item)
    return "\n\n".join(texts), trace


def prompt_sections(prompt: str, mode: str) -> dict[str, str]:
    fields = REF_FIELDS if mode == "Ref2VA" else BASE_FIELDS
    matches = list(re.finditer(r"(?m)^(" + "|".join(fields) + r"):\s*", prompt))
    if [m.group(1) for m in matches] != list(fields):
        raise ValueError("模型输出未遵循官方提示词字段或顺序：" + ", ".join(fields))
    sections = {m.group(1): prompt[m.end():matches[i + 1].start() if i + 1 < len(matches) else len(prompt)].strip()
                for i, m in enumerate(matches)}
    if not all(sections.values()):
        raise ValueError("模型输出的官方提示词字段为空")
    alignment = prompt[:matches[0].start()].strip()
    if alignment:
        sections = {"keyframe_alignment": alignment, **sections}
    return sections

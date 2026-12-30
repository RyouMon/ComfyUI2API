from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from comfyui2api.core.resources import ASSETS

ROOT = ASSETS / "official" / "h3-prompt-writing"
SKILL_ID = "skill-minimax-official-h3-prompt-writing"
DEFAULT_SYSTEM = "根据输入模式和已启用的提示词技能编排视频。遵循技能规定的字段、顺序和语言，保留用户原始对白和画面文字。返回网关要求的 JSON 对象。"
BASE_FIELDS = (
    "integrated_multimodal_description",
    "overall_soundscape",
    "non_diegetic_music",
)
REF_FIELDS = (
    "subject_definitions",
    "summary",
    "retention_analysis",
    "detailed_description",
    "overall_soundscape",
    "non_diegetic_music",
)
KEYFRAME_MODES = frozenset({"I2VA", "FL2VA", "L2VA"})


class PromptFormatError(ValueError):
    def __init__(
        self,
        message: str,
        *,
        missing_fields: list[str] | None = None,
        empty_fields: list[str] | None = None,
        partial_sections: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.missing_fields = list(missing_fields or [])
        self.empty_fields = list(empty_fields or [])
        self.partial_sections = dict(partial_sections or {})


def required_fields(mode: str) -> tuple[str, ...]:
    return REF_FIELDS if mode == "Ref2VA" else BASE_FIELDS


def format_error_message(
    missing_fields: list[str], empty_fields: list[str], mode: str
) -> str:
    parts: list[str] = []
    if missing_fields:
        parts.append("缺少官方提示词必填字段：" + ", ".join(missing_fields))
    if empty_fields:
        parts.append("以下官方提示词字段为空：" + ", ".join(empty_fields))
    if not parts:
        return "模型输出未遵循官方提示词字段或顺序：" + ", ".join(required_fields(mode))
    return "模型输出" + "；".join(parts)


def _canonical_field_name(raw_name: str, allowed: tuple[str, ...]) -> str | None:
    normalized = re.sub(r"[\s\-]+", "_", raw_name.strip().strip("`*_:：").lower())
    if normalized in allowed:
        return normalized
    if normalized == "keyframe_alignment":
        return "keyframe_alignment"
    return None


def _field_regex_fragment(name: str) -> str:
    return r"[_\s\-]+".join(re.escape(part) for part in name.split("_"))


def _strip_leading_field_label(field: str, value: str) -> str:
    frag = _field_regex_fragment(field)
    cleaned = re.sub(
        r"(?i)^[ \t]*(?:(?:#{1,6}[ \t]+)|(?:[-*+][ \t]+)|(?:\d+\.[ \t]+))?(?:\*{1,2}|_{1,2}|`)?"
        + frag
        + r"(?:\*{1,2}|_{1,2}|`)?[ \t]*[:：](?:\*{1,2}|_{1,2})?[ \t]*",
        "",
        value.strip(),
        count=1,
    )
    return cleaned.strip()


def _merge_section_text(existing: str, incoming: str) -> str:
    a, b = existing.strip(), incoming.strip()
    if not a:
        return b
    if not b or b == a or b in a:
        return a
    if a in b:
        return b
    return a + "\n" + b


def _coerce_section_value(field: str, value: Any) -> str:
    if value is None:
        return "N/A" if field == "non_diegetic_music" else ""
    if isinstance(value, list):
        parts = [
            str(item).strip()
            for item in value
            if item is not None and str(item).strip()
        ]
        text = "\n".join(parts)
    elif isinstance(value, str):
        text = value.strip()
    else:
        text = str(value).strip()
    text = _strip_leading_field_label(field, text)
    if not text and field == "non_diegetic_music":
        return "N/A"
    return text


def _order_and_validate_sections(
    collected: dict[str, str],
    present: set[str],
    mode: str,
) -> tuple[dict[str, str], list[str], list[str]]:
    fields = required_fields(mode)
    missing: list[str] = []
    empty: list[str] = []
    ordered: dict[str, str] = {}

    alignment = (collected.get("keyframe_alignment") or "").strip()
    if alignment and mode in KEYFRAME_MODES:
        ordered["keyframe_alignment"] = _strip_leading_field_label(
            "keyframe_alignment", alignment
        )

    for field in fields:
        if field not in present:
            missing.append(field)
            continue
        val = (collected.get(field) or "").strip()
        if not val and field == "non_diegetic_music":
            val = "N/A"
        if not val:
            empty.append(field)
            continue
        ordered[field] = val
    return ordered, missing, empty


def _collect_sections(matches: list, text: str, fields) -> tuple[dict, set]:
    collected: dict[str, str] = {}
    present: set[str] = set()
    for i, match in enumerate(matches):
        raw_name = match.group("md_field") or match.group("field") or ""
        canonical = _canonical_field_name(raw_name, fields)
        if canonical is None:
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[match.end() : end].strip()
        present.add(canonical)
        if body:
            collected[canonical] = _merge_section_text(
                collected.get(canonical, ""), body
            )
        elif canonical not in collected:
            collected[canonical] = ""
    return collected, present


def parse_prompt_sections(
    prompt: str, mode: str
) -> tuple[dict[str, str], list[str], list[str]]:
    """Tolerantly extract official H3 prompt sections from raw text.

    Handles leading whitespace, Markdown heading/bold/list decoration, full-width
    colons, case differences, duplicate headings, and out-of-order sections, while
    still reporting genuinely missing or empty required fields.
    """
    fields = required_fields(mode)
    if not isinstance(prompt, str) or not prompt.strip():
        return {}, list(fields), []

    text = prompt.replace("\r\n", "\n").replace("\r", "\n").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*[ \t]*\n", "", text, count=1)
        text = re.sub(r"\n```[ \t]*$", "", text, count=1)
    candidates = (*fields, "keyframe_alignment") if mode in KEYFRAME_MODES else fields
    joined = "|".join(_field_regex_fragment(name) for name in candidates)
    pattern = re.compile(
        r"(?im)^[ \t]*(?:"
        r"#{1,6}[ \t]+(?:\*{1,2}|_{1,2}|`)?(?P<md_field>"
        + joined
        + r")(?:\*{1,2}|_{1,2}|`)?[ \t]*[:：]?(?:\*{1,2}|_{1,2})?[ \t]*(?=\n|$|\s)"
        r"|"
        r"(?:(?:[-*+][ \t]+)|(?:\d+\.[ \t]+))?(?:\*{1,2}|_{1,2}|`)?(?P<field>"
        + joined
        + r")(?:\*{1,2}|_{1,2}|`)?[ \t]*[:：](?:\*{1,2}|_{1,2})?[ \t]*"
        r")"
    )
    matches = list(pattern.finditer(text))
    if not matches:
        return {}, list(fields), []

    collected, present = _collect_sections(matches, text, fields)

    preamble = text[: matches[0].start()].strip()
    if preamble and mode in KEYFRAME_MODES and not collected.get("keyframe_alignment"):
        collected["keyframe_alignment"] = _strip_leading_field_label(
            "keyframe_alignment", preamble
        )

    return _order_and_validate_sections(collected, present, mode)


def normalize_prompt_sections(
    raw_sections: Any, mode: str
) -> tuple[dict[str, str], list[str], list[str]]:
    """Extract and validate official H3 sections from a structured JSON dict."""
    fields = required_fields(mode)
    if not isinstance(raw_sections, dict):
        return {}, list(fields), []
    collected: dict[str, str] = {}
    present: set[str] = set()
    for key, value in raw_sections.items():
        if not isinstance(key, str):
            continue
        canonical = _canonical_field_name(key, fields)
        if canonical is None:
            continue
        if canonical == "keyframe_alignment" and mode not in KEYFRAME_MODES:
            continue
        present.add(canonical)
        coerced = _coerce_section_value(canonical, value)
        if coerced:
            collected[canonical] = _merge_section_text(
                collected.get(canonical, ""), coerced
            )
        elif canonical not in collected:
            collected[canonical] = ""
    return _order_and_validate_sections(collected, present, mode)


def _merge_section_values(
    source: dict, fields, mode: str, collected: dict, present: set
) -> None:
    for key, value in source.items():
        canonical = _canonical_field_name(key, fields)
        if canonical is None:
            continue
        if canonical == "keyframe_alignment" and mode not in KEYFRAME_MODES:
            continue
        text = str(value or "").strip()
        if text:
            collected[canonical] = text
            present.add(canonical)
        elif canonical not in present and key in source:
            collected[canonical] = ""
            present.add(canonical)


def merge_prompt_sections(
    primary: dict[str, str],
    fallback: dict[str, str],
    mode: str,
) -> tuple[dict[str, str], list[str], list[str]]:
    """Merge two partial section dicts (primary wins when non-empty) in official order."""
    fields = required_fields(mode)
    collected: dict[str, str] = {}
    present: set[str] = set()
    for source in (fallback, primary):
        if not isinstance(source, dict):
            continue
        _merge_section_values(source, fields, mode, collected, present)
    return _order_and_validate_sections(collected, present, mode)


def extract_official_sections(
    parsed: dict[str, Any], mode: str
) -> tuple[dict[str, str], list[str], list[str]]:
    """Extract official H3 sections from parsed Context IR JSON (structured or string prompt)."""
    from_prompt: dict[str, str] = {}
    seen_empty: set[str] = set()
    if isinstance(parsed.get("prompt"), str) and parsed["prompt"].strip():
        from_prompt, _, empty_p = parse_prompt_sections(parsed["prompt"], mode)
        seen_empty.update(empty_p)

    from_top_level, _, empty_t = normalize_prompt_sections(parsed, mode)
    seen_empty.update(empty_t)
    from_structured: dict[str, str] = {}
    if isinstance(parsed.get("prompt_sections"), dict):
        from_structured, _, empty_s = normalize_prompt_sections(
            parsed["prompt_sections"], mode
        )
        seen_empty.update(empty_s)

    combined_fallback, _, _ = merge_prompt_sections(from_top_level, from_prompt, mode)
    sections, missing, empty = merge_prompt_sections(
        from_structured, combined_fallback, mode
    )
    final_missing = [f for f in missing if f not in seen_empty]
    final_empty = list(
        dict.fromkeys([*empty, *(f for f in missing if f in seen_empty)])
    )
    return sections, final_missing, final_empty


def format_official_prompt(sections: dict[str, str], mode: str) -> str:
    """Deterministically serialize validated sections into canonical official H3 prompt text."""
    fields = required_fields(mode)
    if mode == "Ref2VA":
        return "\n\n".join(f"{field}:\n{sections[field].strip()}" for field in fields)
    blocks: list[str] = []
    alignment = (sections.get("keyframe_alignment") or "").strip()
    if alignment and mode in KEYFRAME_MODES:
        blocks.append(alignment)
    for field in fields:
        val = sections[field].strip()
        blocks.append(f"{field}:\n{val}" if "\n" in val else f"{field}: {val}")
    return "\n\n".join(blocks)


def manifest() -> dict[str, Any]:
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8-sig"))


def read_official(path: str) -> str:
    item = next((x for x in manifest()["files"] if x["path"] == path), None)
    if item is None:
        raise ValueError("官方技能文件不存在")
    data = (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("官方技能文件完整性校验失败")
    return data.decode("utf-8")


def public_source(content: str) -> dict[str, Any]:
    source = manifest()
    source["verified"] = content == read_official("SKILL.md")
    source["files"] = [
        {**x, "url": f"/admin/skills/{SKILL_ID}/files/{x['path']}"}
        for x in source["files"]
    ]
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


def prompt_sections(prompt: str, mode: str) -> dict[str, str]:
    sections, missing, empty = parse_prompt_sections(prompt, mode)
    if missing or empty:
        raise PromptFormatError(
            format_error_message(missing, empty, mode),
            missing_fields=missing,
            empty_fields=empty,
            partial_sections=sections,
        )
    return sections

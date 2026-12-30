from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from comfyui2api.clients.llm import LLMError, OpenAICompatibleClient, _strip_json
from comfyui2api.core.audit import safe_json
from comfyui2api.core.clock import utc_now
from comfyui2api.prompting.skills.official import (
    extract_official_sections,
    format_error_message,
    format_official_prompt,
    merge_prompt_sections,
)


def _repair_messages(
    missing_or_empty: list, mode_name: str, messages: list, raw: str
) -> list:
    body_hint = ""
    if "detailed_description" in missing_or_empty:
        body_hint = "特别注意：必须补写完整的 detailed_description，按播放顺序逐镜头（[Shot 1] ...）详细描述画面风格、主体外观与位置、动作变化、镜头运动、引用标签（<Subject N>/<Picture N>/<Video N>/<Audio N>）及声音，与已写的 subject_definitions / summary / retention_analysis 保持完全一致。"
    elif "integrated_multimodal_description" in missing_or_empty:
        body_hint = "特别注意：必须补写完整的 integrated_multimodal_description，按时间线（[Shot 1] ...）详细描述画面风格、主体动作、镜头变化与声音。"
    repair_prompt = (
        f"你刚才的返回缺少或留空了当前 {mode_name} 模式的官方提示词必填字段：{', '.join(missing_or_empty)}。"
        + body_hint
        + '请返回一个纯 JSON 对象，包含 "prompt_sections" 对象并补齐上述所有缺失/为空的字段（全部英文叙述；对白、歌词和可见文字保留原语言；无配乐时 non_diegetic_music 填 "N/A"）。不要输出 Markdown。'
    )
    repair_messages = [
        *messages,
        {"role": "assistant", "content": raw},
        {"role": "user", "content": repair_prompt},
    ]
    return repair_messages


async def _request_repair(
    client: OpenAICompatibleClient,
    provider: dict,
    repair_messages: list,
    repair_trace: dict,
    trace: dict,
    trace_path: Path,
    missing: list,
    empty: list,
    mode_name: str,
) -> str:
    try:
        repair_raw = await client.complete(
            provider, repair_messages, response_format={"type": "json_object"}
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        repair_trace.update(
            status="failed",
            completed_at=utc_now(),
            error=str(exc),
            error_code=getattr(exc, "code", "IR_PROMPT_FORMAT"),
            llm=client.last_response_metadata,
        )
        trace_path.write_text(
            json.dumps(safe_json(trace), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        raise LLMError(
            format_error_message(missing, empty, mode_name), "IR_PROMPT_FORMAT"
        ) from exc
    repair_trace.update(
        completed_at=utc_now(), response=repair_raw, llm=client.last_response_metadata
    )
    return repair_raw


def _parse_repair(
    repair_raw: str,
    repair_trace: dict,
    trace: dict,
    trace_path: Path,
    missing: list,
    empty: list,
    mode_name: str,
) -> dict:
    try:
        repair_parsed = json.loads(_strip_json(repair_raw), strict=False)
    except json.JSONDecodeError as exc:
        repair_trace.update(status="failed", error="格式修复返回的不是有效 JSON")
        trace_path.write_text(
            json.dumps(safe_json(trace), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        raise LLMError(
            format_error_message(missing, empty, mode_name), "IR_PROMPT_FORMAT"
        ) from exc
    if not isinstance(repair_parsed, dict):
        repair_trace.update(status="failed", error="格式修复返回的不是 JSON 对象")
        trace_path.write_text(
            json.dumps(safe_json(trace), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        raise LLMError(
            format_error_message(missing, empty, mode_name), "IR_PROMPT_FORMAT"
        )
    return repair_parsed


def _merge_repair(
    repair_parsed: dict, mode_name: str, sections: dict, empty: list, parsed: dict
) -> tuple[dict, list, list]:
    repaired_sections, _, repair_empty = extract_official_sections(
        repair_parsed, mode_name
    )
    sections, final_missing, final_empty = merge_prompt_sections(
        repaired_sections, sections, mode_name
    )
    seen_empty = set(empty) | set(repair_empty)
    resolved_missing = [f for f in final_missing if f not in seen_empty]
    resolved_empty = list(
        dict.fromkeys([*final_empty, *(f for f in final_missing if f in seen_empty)])
    )
    for meta_key in (
        "workflow_id",
        "references",
        "aspect_ratio",
        "target_aspect_ratio",
        "wh_ratio",
        "notes",
    ):
        if not parsed.get(meta_key) and repair_parsed.get(meta_key):
            parsed[meta_key] = repair_parsed[meta_key]
    return sections, resolved_missing, resolved_empty


async def ensure_official_prompt(
    parsed: dict,
    mode_name: str,
    messages: list,
    raw: str,
    client: OpenAICompatibleClient,
    provider: dict,
    trace: dict,
    trace_path: Path,
) -> None:
    sections, missing, empty = extract_official_sections(parsed, mode_name)
    if missing or empty:
        missing_or_empty = list(dict.fromkeys([*missing, *empty]))
        repair_messages = _repair_messages(missing_or_empty, mode_name, messages, raw)
        repair_trace: dict[str, Any] = {
            "triggered": True,
            "missing_fields": missing,
            "empty_fields": empty,
            "started_at": utc_now(),
            "status": "running",
        }
        trace["format_repair"] = repair_trace
        trace_path.write_text(
            json.dumps(safe_json(trace), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        repair_raw = await _request_repair(
            client,
            provider,
            repair_messages,
            repair_trace,
            trace,
            trace_path,
            missing,
            empty,
            mode_name,
        )
        repair_parsed = _parse_repair(
            repair_raw, repair_trace, trace, trace_path, missing, empty, mode_name
        )
        sections, resolved_missing, resolved_empty = _merge_repair(
            repair_parsed, mode_name, sections, empty, parsed
        )
        if resolved_missing or resolved_empty:
            repair_trace.update(
                status="failed",
                remaining_missing=resolved_missing,
                remaining_empty=resolved_empty,
            )
            trace_path.write_text(
                json.dumps(safe_json(trace), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            raise LLMError(
                format_error_message(resolved_missing, resolved_empty, mode_name),
                "IR_PROMPT_FORMAT",
            )
        repair_trace.update(status="completed", repaired_fields=missing_or_empty)
        parsed["format_repaired"] = True
        trace_path.write_text(
            json.dumps(safe_json(trace), ensure_ascii=False, indent=2), encoding="utf-8"
        )
    parsed["prompt_sections"] = sections
    parsed["prompt"] = format_official_prompt(sections, mode_name)

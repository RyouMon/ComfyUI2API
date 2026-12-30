"""Bridge the editable MAGI-2 guide to SandAI's two caption formats."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from comfyui2api.clients.llm import LLMError, OpenAICompatibleClient
from comfyui2api.prompting.magi2.upstream.pe_markdown import render_markdown
from comfyui2api.prompting.magi2.upstream.pe_schemas import I2V_RESPONSE_SCHEMA, T2V_RESPONSE_SCHEMA
from comfyui2api.prompting.understanding import preview_part

SCHEMAS = {"T2V": T2V_RESPONSE_SCHEMA, "I2V": I2V_RESPONSE_SCHEMA}


def selected_mode(skills: list[dict]) -> str | None:
    # The SKILL.md name survives guide copies and ZIP imports with new IDs.
    skill = next((s for s in skills if s.get("slug") == "magi-2-prompt-enhancement"), None)
    if not skill:
        return None
    files = {f["path"] for f in skill["files"]}
    matches = [mode for mode in SCHEMAS if f"prompts/{mode.lower()}.md" in files]
    if len(matches) > 1:
        raise LLMError("MAGI-2 的两个模板同时生效，请检查技能文件的生效模式", "IR_CONFIG_INVALID")
    skill["mode"] = matches[0] if matches else "passthrough"
    return skill["mode"]


def messages(
    system: str, template: str, inputs: dict[str, Any], mode: str, provider: dict, task_dir: Path,
) -> list[dict]:
    seconds = inputs["duration"]
    rules = (
        f"\nMAGI-2 {mode}. The gateway duration is {seconds} seconds. It overrides the template's "
        "10-second default and examples. Scale all timing to the requested duration. "
        "Use the exact requested aspect ratio when provided. "
    )
    if mode == "T2V":
        rules += (
            f"Set global_layer.video_metadata.duration to {seconds} and cover 00:00.0 through "
            f"00:{seconds:02d}.0 in timeline_segments. For auto ratio, choose a concrete W:H "
            "for global_layer.video_metadata.aspect_ratio based on the scene."
        )
    else:
        rules += f"Treat the visual observations as the first frame. Cover [0.0, {seconds}.0] in shot_timeline."
    # Keep the user's text out of the system role, even when it contains template syntax.
    prompt = template.replace("{variation_seed}", "").replace("{user_input_text}", inputs["intent"])
    context = {key: inputs[key] for key in ("duration", "ratio", "generateAudio")}
    if "{user_input_text}" not in template:
        context["intent"] = inputs["intent"]
    frame = None
    if mode == "I2V":
        context["mediaUnderstanding"] = inputs["mediaUnderstanding"]
        # Send the preview only to the vision model that already saw it. A separate
        # text-only writer can still use the cached first-frame observations.
        for asset in inputs["mediaUnderstanding"].get("assets", []):
            visual = asset.get("visual") or {}
            if (asset.get("role") == "first_frame" and asset.get("artifacts")
                    and visual.get("provider_id") == provider.get("id")
                    and visual.get("model") == provider.get("model")):
                frame = preview_part(task_dir / asset["artifacts"][0])
                break
    text = prompt + "\n\n" + json.dumps(context, ensure_ascii=False)
    return [
        {"role": "system", "content": system + rules},
        {"role": "user", "content": [{"type": "text", "text": text}, frame] if frame else text},
    ]


async def complete(client: OpenAICompatibleClient, provider: dict, messages: list[dict], mode: str) -> str:
    schema = SCHEMAS[mode]
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": f"{mode}EnhanceResult", "schema": schema, "strict": True},
    }
    # Use the upstream budget unless the provider or individual model has one.
    provider = {**provider, "config_json": {"max_tokens": 16384, **(provider.get("config_json") or {})}}
    try:
        return await client.complete(provider, messages, response_format=response_format)
    except LLMError as exc:
        # Some OpenAI-compatible endpoints accept only JSON object mode.
        detail = str(exc).lower()
        if (exc.code != "LLM_HTTP" or not any(code in detail for code in ("http 400", "http 422"))
                or not any(key in detail for key in ("json_schema", "response_format"))):
            raise
        messages[0]["content"] += "\nJSON schema:\n" + json.dumps(schema, separators=(",", ":"))
        return await client.complete(provider, messages, response_format={"type": "json_object"})


def render(result: dict, mode: str, workflow_id: str | None) -> dict:
    """Keep gateway metadata out of the Markdown sent to the workflow."""
    caption = {}
    for name, field in SCHEMAS[mode]["properties"].items():
        value = result.get(name)
        expected = dict if field["type"] == "object" else list
        if not isinstance(value, expected) or (expected is dict and not value):
            raise LLMError(f"MAGI-2 {mode} 缺少或无效的提示词字段：{name}", "IR_PROMPT_FORMAT")
        caption[name] = value
    timeline = caption["dynamic_layer"].get("timeline_segments") if mode == "T2V" else caption["shot_timeline"]
    if not isinstance(timeline, list) or not timeline or not all(isinstance(shot, dict) and shot for shot in timeline):
        raise LLMError(f"MAGI-2 {mode} 未返回有效的镜头时间线", "IR_PROMPT_FORMAT")
    prompt = render_markdown(caption).strip()
    if not prompt:
        raise LLMError(f"MAGI-2 {mode} 返回了空提示词", "IR_PROMPT_FORMAT")
    metadata = caption.get("global_layer", {}).get("video_metadata")
    return {
        "prompt": prompt,
        "caption": caption,
        "magi_mode": mode,
        "workflow_id": workflow_id,
        "aspect_ratio": metadata.get("aspect_ratio") if isinstance(metadata, dict) else None,
        "references": [{"type": "image", "index": 1}] if mode == "I2V" else [],
    }

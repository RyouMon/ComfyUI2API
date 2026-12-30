"""Portable, editable Agent Skills packages stored with their owning model guide.

Files are data: this prompt-only runtime never executes bundled scripts. References
are selected by explicit per-file context/mode settings rather than a magic skill ID.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import json
import re
import unicodedata
from typing import Any

import yaml

FORMAT = "agent-skills/v1"
MAX_FILES = 100
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_PACKAGE_BYTES = 8 * 1024 * 1024
MODES = {
    "text",
    "image",
    "first",
    "reference",
    "edit",
    "T2VA",
    "I2VA",
    "L2VA",
    "FL2VA",
    "Ref2VA",
}


def safe_path(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 240:
        raise ValueError("技能文件路径不能为空或超过 240 个字符")
    parts = value.split("/")
    if (
        any(p in {"", ".", ".."} or p != p.strip() or p.endswith(".") for p in parts)
        or any(c in value for c in '\\:*?"<>|')
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError(f"技能文件必须使用安全的相对路径：{value}")
    if any(
        re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", p)
        for p in parts
    ):
        raise ValueError(f"技能文件路径使用了系统保留名：{value}")
    return value


def _validate_identity(meta: dict) -> None:
    name = meta.get("name")
    if (
        not isinstance(name, str)
        or not 1 <= len(name) <= 64
        or name != name.lower()
        or name.startswith("-")
        or name.endswith("-")
        or "--" in name
        or not all(c.isalnum() or c == "-" for c in name)
    ):
        raise ValueError(
            "SKILL.md name 须为 1–64 位小写字母、数字或单连字符，且不能以连字符开头或结尾"
        )
    description = meta.get("description")
    if (
        not isinstance(description, str)
        or not description.strip()
        or len(description) > 1024
    ):
        raise ValueError("SKILL.md description 须为 1–1024 个字符的说明")


def _validate_attributes(meta: dict) -> None:
    for key, limit in (
        ("compatibility", 500),
        ("license", None),
        ("allowed-tools", None),
    ):
        if key in meta and (
            not isinstance(meta[key], str)
            or (limit and not 1 <= len(meta[key]) <= limit)
        ):
            raise ValueError(
                f"SKILL.md {key} 须为文本" + (f"，长度为 1–{limit}" if limit else "")
            )
    if "metadata" in meta and (
        not isinstance(meta["metadata"], dict)
        or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in meta["metadata"].items()
        )
    ):
        raise ValueError("SKILL.md metadata 须为字符串键值对")


def metadata(content: str) -> dict:
    match = re.match(r"\A\ufeff?---\r?\n(.*?)\r?\n---(?:\r?\n|$)", content, re.S)
    if not match:
        raise ValueError(
            "SKILL.md 必须包含 YAML frontmatter（---、name、description、---）"
        )
    try:
        meta = yaml.safe_load(match[1])
    except yaml.YAMLError as exc:
        raise ValueError("SKILL.md 的 YAML frontmatter 无效") from exc
    if not isinstance(meta, dict):
        raise ValueError("SKILL.md frontmatter 必须是对象")
    _validate_identity(meta)
    _validate_attributes(meta)
    return meta


def _legacy_document(skill: dict) -> str:
    content = str(skill.get("content") or "")
    if content.lstrip("\ufeff").startswith("---\n") or content.lstrip(
        "\ufeff"
    ).startswith("---\r\n"):
        return content
    name = (
        re.sub(
            r"[^a-z0-9]+",
            "-",
            str(skill.get("slug") or skill.get("id") or "custom-skill").lower(),
        )
        .strip("-")[:64]
        .rstrip("-")
        or "custom-skill"
    )
    description = str(skill.get("description") or skill.get("name") or name)[:1024]
    return f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n\n{content}"


def materialize(skill: dict) -> dict:
    """Upgrade legacy skills in memory; never replace an already editable package."""
    result = copy.deepcopy(skill)
    if "files" in result:
        return result
    from comfyui2api.prompting.skills.official import SKILL_ID, manifest, read_official

    result.update(
        format=FORMAT,
        files=[
            {
                "path": "SKILL.md",
                "content": _legacy_document(result),
                "include_in_context": True,
                "modes": [],
            }
        ],
    )
    if result.get("id") == SKILL_ID:
        result["files"].extend(
            [
                {
                    "path": "references/base-en.txt",
                    "content": read_official("references/base-en.txt"),
                    "include_in_context": True,
                    "modes": [],
                },
                {
                    "path": "references/ref-en.txt",
                    "content": read_official("references/ref-en.txt"),
                    "include_in_context": True,
                    "modes": ["Ref2VA"],
                },
                {
                    "path": "references/gateway-adapter.md",
                    "content": (
                        "# Gateway adapter rules (local, not part of the official skill)\n\n"
                        "Selected input mode: {{input_mode}}. Requested duration: {{seconds}} seconds. "
                        "Apply the selected mode's format, not the other mode's examples. "
                        "The local workflow supports 1–15 seconds; for 1–3 seconds use one small continuous action in one shot, "
                        "without extending to the official guide's 4-second suggested minimum. "
                        "All official rewrite fields are English; preserve dialogue/lyrics/visible text in their original language. "
                        "Wrap the final complete prompt in the gateway JSON prompt string; workflow_id, references and notes stay outside it.\n"
                    ),
                    "include_in_context": True,
                    "modes": [],
                },
            ]
        )
        source = manifest()
        result["source"] = {
            **(result.get("source") or {}),
            "url": source["source_url"],
            **source,
        }
        result.setdefault("provenance", "official")
    result["content"] = result["files"][0]["content"]
    return result


def _modes(raw: Any) -> list[str]:
    if not isinstance(raw, list) or any(
        not isinstance(x, str) or x not in MODES for x in raw
    ):
        raise ValueError("技能生效模式不受支持")
    return list(dict.fromkeys(raw))


def _decode_file(file: dict, path: str) -> tuple[str, str, bytes]:
    content = file.get("content")
    encoding = file.get("encoding", "utf-8")
    if not isinstance(content, str) or len(content) > MAX_FILE_BYTES * 2:
        raise ValueError(f"文件内容无效或超过 2 MiB：{path}")
    if encoding not in {"utf-8", "base64"}:
        raise ValueError(f"不支持的文件编码：{path}")
    try:
        data = (
            base64.b64decode(content, validate=True)
            if encoding == "base64"
            else content.encode("utf-8")
        )
    except (ValueError, binascii.Error, UnicodeError) as exc:
        raise ValueError(f"文件内容编码无效：{path}") from exc
    return content, encoding, data


def _context_file(file: dict, path: str, content: str, encoding: str) -> dict:
    include = file.get(
        "include_in_context",
        encoding == "utf-8" and (path == "SKILL.md" or path.startswith("references/")),
    )
    if not isinstance(include, bool):
        raise ValueError(f"文件的加入提示词选项须为布尔值：{path}")
    if encoding == "base64" and include:
        raise ValueError("二进制资源不能作为提示词文本加载")
    return {
        "path": path,
        "content": content,
        "encoding": encoding,
        "include_in_context": include,
        "modes": _modes(file.get("modes", [])),
    }


def _validate_files(files: list) -> list:
    total, seen, clean = 0, set(), []
    for file in files:
        if not isinstance(file, dict):
            raise ValueError("技能文件必须是对象")
        path = safe_path(file.get("path"))
        key = unicodedata.normalize("NFC", path).casefold()
        if key in seen:
            raise ValueError(f"技能文件路径重复：{path}")
        seen.add(key)
        content, encoding, data = _decode_file(file, path)
        total += len(data)
        if len(data) > MAX_FILE_BYTES or total > MAX_PACKAGE_BYTES:
            raise ValueError("技能文件上限为 2 MiB，技能包总上限为 8 MiB")
        clean.append(_context_file(file, path, content, encoding))
    return clean


def normalise(skill: dict) -> dict:
    if (
        not isinstance(skill, dict)
        or not isinstance(skill.get("id"), str)
        or not skill["id"].strip()
        or not isinstance(skill.get("name"), str)
        or not skill["name"].strip()
    ):
        raise ValueError("指南 Skills 必须包含 id 和名称")
    result = materialize(skill)
    files = result.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError(f"每个技能须包含 1–{MAX_FILES} 个文件")
    clean = _validate_files(files)
    root = next((f for f in clean if f["path"] == "SKILL.md"), None)
    if root is None or root["encoding"] != "utf-8":
        raise ValueError("技能目录根部必须有 UTF-8 的 SKILL.md")
    root.update(include_in_context=True, modes=[])
    meta = metadata(root["content"])
    result.update(
        format=FORMAT,
        files=clean,
        content=root["content"],
        metadata=meta,
        modes=_modes(result.get("modes", [])),
    )
    return result


def _render_skill(
    skill: dict, modes: set, input_mode: str, request: dict
) -> tuple[list, list]:
    selected = [
        f
        for f in skill["files"]
        if f["include_in_context"]
        and (not f["modes"] or modes.intersection(f["modes"]))
    ]
    parts = [f"## Skill: {skill['name']}"]
    for file in selected:
        text = (
            file["content"]
            .replace("{{input_mode}}", input_mode)
            .replace("{{seconds}}", str(request.get("seconds", "")))
        )
        parts.append(f"### File: {file['path']}\n{text}")
    return selected, parts


def _verify_sources(skill: dict, source: dict) -> tuple[dict, bool]:
    official_files = (
        [
            f
            for f in source.get("files", [])
            if isinstance(f, dict) and isinstance(f.get("path"), str)
        ]
        if isinstance(source.get("files"), list)
        else []
    )
    all_hashes = {
        f["path"]: hashlib.sha256(f["content"].encode()).hexdigest()
        for f in skill["files"]
        if f["encoding"] == "utf-8"
    }
    verified = bool(official_files) and all(
        all_hashes.get(f["path"]) == f.get("sha256") for f in official_files
    )
    return all_hashes, verified


def _skill_trace(skill: dict, selected: list, input_mode: str) -> dict:
    hashes = [
        {"path": f["path"], "sha256": hashlib.sha256(f["content"].encode()).hexdigest()}
        for f in selected
    ]
    source = skill.get("source") if isinstance(skill.get("source"), dict) else {}
    all_hashes, verified = _verify_sources(skill, source)
    return {
        "id": skill["id"],
        "name": skill["name"],
        "slug": skill["metadata"]["name"],
        "sha256": all_hashes["SKILL.md"],
        "files": hashes,
        "mode": input_mode,
        "source": source,
        "source_url": source.get("url") or source.get("source_url"),
        "repository": source.get("repository"),
        "commit": source.get("commit"),
        "provenance": skill.get("provenance"),
        "official": verified,
    }


def bundle(skills: list[dict], request: dict) -> tuple[str, list[dict]]:
    from comfyui2api.prompting.skills.official import h3_mode

    input_mode = h3_mode(request)
    modes = {request.get("generation_mode"), request.get("mode"), input_mode}
    if (
        not request.get("generation_mode")
        and request.get("mode") == "image"
        and input_mode == "I2VA"
    ):
        modes.add("first")
    texts, traces = [], []
    for raw in skills:
        if not raw.get("enabled", True) or (
            raw.get("modes") and not modes.intersection(raw["modes"])
        ):
            continue
        skill = normalise(raw)
        selected, parts = _render_skill(skill, modes, input_mode, request)
        traces.append(_skill_trace(skill, selected, input_mode))
        texts.append("\n\n".join(parts))
    return "\n\n".join(texts), traces

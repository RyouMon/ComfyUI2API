"""Interpret ordered ComfyUI object_info input specifications and widget defaults."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

DYNAMIC_COMBO = "COMFY_DYNAMICCOMBO_V3"
AUTOGROW = "COMFY_AUTOGROW_V3"
_WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO", DYNAMIC_COMBO}
_UPLOAD_KEYS = ("image_upload", "video_upload", "audio_upload")


def socket_type(kind: Any) -> str:
    if isinstance(kind, list):
        return "COMBO"
    return kind if isinstance(kind, str) and kind else "*"


@dataclass(frozen=True)
class InputSpec:
    name: str
    kind: Any
    options: dict[str, Any]

    @property
    def is_widget(self) -> bool:
        if self.options.get("forceInput") or self.options.get("hidden"):
            return False
        return isinstance(self.kind, list) or self.kind in _WIDGET_TYPES

    @property
    def upload(self) -> bool:
        return any(self.options.get(key) for key in _UPLOAD_KEYS)

    @property
    def choices(self) -> list:
        choices = self.options.get("options")
        return choices if isinstance(choices, list) else []

    def default(self) -> Any:
        if "default" in self.options:
            return copy.deepcopy(self.options["default"])
        if isinstance(self.kind, list):
            return copy.deepcopy(self.kind[0]) if self.kind else ""
        if self.kind == "COMBO" and self.choices:
            first = self.choices[0]
            return first.get("key", "") if isinstance(first, dict) else first
        return {"INT": 0, "FLOAT": 0.0, "BOOLEAN": False}.get(self.kind, "")

    def default_choice(self) -> Any:
        # A linked or absent dynamic selector always expands the first branch,
        # even when the definition declares a different scalar default.
        choices = self.choices
        return (
            choices[0].get("key", "")
            if choices and isinstance(choices[0], dict)
            else ""
        )

    def children(self, selected: Any) -> Iterator[InputSpec]:
        chosen = next(
            (
                item
                for item in self.choices
                if isinstance(item, dict) and item.get("key") == selected
            ),
            None,
        )
        if not chosen:
            return
        for _, specs in _buckets(chosen.get("inputs")):
            for name, raw in specs.items():
                yield _parse(f"{self.name}.{name}", raw)


def _parse(name: str, raw: Any) -> InputSpec:
    if isinstance(raw, list) and raw:
        options = raw[1] if len(raw) > 1 and isinstance(raw[1], dict) else {}
        return InputSpec(name, raw[0], options)
    return InputSpec(name, raw, {})


def _buckets(section: Any) -> Iterator[tuple[str, dict]]:
    if isinstance(section, dict):
        for bucket in ("required", "optional"):
            specs = section.get(bucket)
            if isinstance(specs, dict):
                yield bucket, specs


def ordered_inputs(definition: dict) -> Iterator[InputSpec]:
    """Respect input_order, then append any omitted fields in declaration order."""
    order = definition.get("input_order")
    seen = set()
    for bucket, specs in _buckets(definition.get("input")):
        names = order.get(bucket) if isinstance(order, dict) else None
        keys = [*names, *specs] if isinstance(names, list) else specs
        for name in keys:
            if name in specs and name not in seen:
                seen.add(name)
                yield _parse(name, specs[name])

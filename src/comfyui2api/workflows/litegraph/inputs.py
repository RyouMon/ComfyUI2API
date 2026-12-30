"""Render a node's input sockets and positional and named widget values together."""

from __future__ import annotations

import copy
import re
from typing import Any

from comfyui2api.workflows.litegraph.graph import Node
from comfyui2api.workflows.litegraph.links import Wiring
from comfyui2api.workflows.litegraph.specs import (
    AUTOGROW,
    DYNAMIC_COMBO,
    InputSpec,
    ordered_inputs,
    socket_type,
)

_CONTROL = "control_after_generate"
_OPTION = re.compile(r"^option(\d+)$")


def _combo_order(name: str) -> tuple[int, int, str]:
    if name == "choice":
        return 0, 0, name
    if name == "index":
        return 1, 0, name
    match = _OPTION.match(name)
    if match:
        return 2, int(match.group(1)), name
    return 3, 0, name


class NodeInputs:
    def __init__(self, node: Node, wiring: Wiring):
        self.node = node
        self.wiring = wiring
        self.sockets: list[dict[str, Any]] = []
        self.values: list[Any] = []
        self.named: dict[str, Any] = {}
        self._consumed: set[str] = set()
        for spec in ordered_inputs(node.definition):
            self._declared(spec)
        self._extras()

    def _socket(self, name: str, kind: str, *, widget: bool = False) -> None:
        # Inputs are append-only. A slot's final index is known at insertion.
        source = self.node.sources.get(name)
        entry: dict[str, Any] = {"name": name, "type": kind}
        link = (
            self.wiring.connect(source, self.node.id, len(self.sockets), kind)
            if source
            else None
        )
        # Preserve the serialized field order of linked widgets. Dynamic
        # selectors always put widget before link, even when connected.
        if source and kind != DYNAMIC_COMBO:
            entry["link"] = link
        if widget:
            entry["widget"] = {"name": name}
        entry.setdefault("link", link)
        self.sockets.append(entry)

    def _value(self, name: str, value: Any) -> None:
        self.values.append(value)
        self.named[name] = value

    def _control(self) -> None:
        self._value(_CONTROL, self.node.inputs.get(_CONTROL, "fixed"))
        self._consumed.add(_CONTROL)

    def _declared(self, spec: InputSpec, *, nested: bool = False) -> None:
        name = spec.name
        self._consumed.add(name)
        if spec.kind == DYNAMIC_COMBO:
            self._dynamic(spec)
            return

        linked = name in self.node.sources
        kind = socket_type(spec.kind)
        if not spec.is_widget:
            # Only top-level, visible, non-growing sockets reserve an empty slot.
            if linked or (
                not nested and not spec.options.get("hidden") and spec.kind != AUTOGROW
            ):
                self._socket(name, kind)
            return

        self._socket(name, kind, widget=True)
        raw = self.node.inputs.get(name)
        self._value(
            name, spec.default() if linked or raw is None else copy.deepcopy(raw)
        )
        if not nested:
            if spec.options.get(_CONTROL):
                self._control()
            if spec.upload:
                self.values.append("image")

    def _dynamic(self, spec: InputSpec) -> None:
        self._socket(spec.name, DYNAMIC_COMBO, widget=True)
        selected = self.node.inputs.get(spec.name)
        if selected is None or spec.name in self.node.sources:
            selected = spec.default_choice()
        self.values.append(copy.deepcopy(selected))
        self.named[spec.name] = copy.deepcopy(selected)
        for child in spec.children(selected):
            self._declared(child, nested=True)

    def _extras(self) -> None:
        # A partially described node can infer extra socket types from its
        # sources. A fully offline node uses wildcard sockets instead.
        offline = not self.node.definition
        scalars = []
        for name in self.node.inputs:
            if name in self._consumed:
                continue
            source = self.node.sources.get(name)
            if source:
                self._socket(name, "*" if offline else self.wiring.source_type(source))
            else:
                scalars.append(name)

        self._extra_values(scalars, offline)

    def _extra_values(self, scalars: list[str], offline: bool) -> None:
        if self.node.class_type == "CustomCombo":
            scalars.sort(key=_combo_order)
        for name in scalars:
            if offline and name == _CONTROL:
                continue
            value = copy.deepcopy(self.node.inputs[name])
            self._value(name, value)
            if (
                offline
                and name in {"seed", "noise_seed"}
                and isinstance(value, int)
                and not isinstance(value, bool)
            ):
                self._control()

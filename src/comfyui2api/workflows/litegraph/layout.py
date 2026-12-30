"""Topological column order and LiteGraph canvas geometry."""

from __future__ import annotations

from typing import Any

from comfyui2api.workflows.litegraph.graph import Node

_COLUMN_STEP = 440
_ROW_GAP = 48
_HEADER_HEIGHT = 54
_SLOT_HEIGHT = 24
_WIDGET_HEIGHT = 28


def _dependencies(key: str, node: Node) -> tuple[str, ...]:
    # A source with multiple wires counts once. Preserve first-reference order
    # so even a cycle with more than one entry point has a repeatable layout.
    return tuple(dict.fromkeys(src for src, _ in node.sources.values() if src != key))


def column_order(nodes: dict[str, Node]) -> list[tuple[str, int]]:
    dependencies = {key: _dependencies(key, node) for key, node in nodes.items()}
    depth: dict[str, int] = {}
    visiting: set[str] = set()

    def column(key: str) -> int:
        if key in depth:
            return depth[key]
        if key in visiting:
            return 0
        visiting.add(key)
        depth[key] = max((column(src) + 1 for src in dependencies[key]), default=0)
        visiting.remove(key)
        return depth[key]

    for key in nodes:
        column(key)

    def order(key: str) -> tuple[int, int, int, str]:
        number = int(key) if key.isdigit() else 10**9
        return depth[key], len(dependencies[key]), number, key

    return [(key, depth[key]) for key in sorted(nodes, key=order)]


class Canvas:
    """Stack nodes vertically within their column, using the displayed height."""

    def __init__(self) -> None:
        self._next_y: dict[int, int] = {}

    def place(
        self, column: int, slots: int, values: list[Any]
    ) -> tuple[list[int], list[int]]:
        long_text = any(isinstance(value, str) and len(value) > 80 for value in values)
        width = 400 if long_text else 340
        height = max(
            90,
            _HEADER_HEIGHT
            + slots * _SLOT_HEIGHT
            + min(len(values), 16) * _WIDGET_HEIGHT,
        )
        if long_text:
            height += 80
        y = self._next_y.get(column, 0)
        self._next_y[column] = y + height + _ROW_GAP
        return [column * _COLUMN_STEP, y], [width, height]

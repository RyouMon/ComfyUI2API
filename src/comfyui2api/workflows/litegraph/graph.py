"""Normalize API nodes and identify input references once for wiring and layout."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

Source = tuple[str, int]


@dataclass(frozen=True)
class Node:
    id: int
    class_type: str
    title: str
    definition: dict[str, Any]
    inputs: dict[str, Any]
    sources: dict[str, Source]


def _node_ids(graph: dict[str, Any]) -> dict[str, int]:
    # Reserve positive numeric IDs first. For "1" and "01" the first one
    # keeps the numeric ID. Subgraph and colliding keys follow in lexical order.
    ids = {}
    used = set()
    for key in graph:
        if key.isdigit():
            number = int(key)
            if number > 0 and number not in used:
                ids[key] = number
                used.add(number)

    remaining = sorted(graph.keys() - ids.keys())
    for number, key in enumerate(remaining, start=max(used, default=0) + 1):
        ids[key] = number
    return ids


def _is_link(value: Any, graph: dict[str, Any]) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[1], int)
        and not isinstance(value[1], bool)
        and value[1] >= 0
        and str(value[0]) in graph
    )


def _node(number: int, raw: dict, graph: dict, info: dict) -> Node:
    inputs = raw.get("inputs") if isinstance(raw.get("inputs"), dict) else {}
    definition = info.get(raw["class_type"])
    title = raw["_meta"].get("title") if isinstance(raw.get("_meta"), dict) else None
    return Node(
        id=number,
        class_type=raw["class_type"],
        title=title.strip() if isinstance(title, str) else "",
        definition=definition if isinstance(definition, dict) else {},
        inputs=inputs,
        sources={
            name: (str(v[0]), v[1]) for name, v in inputs.items() if _is_link(v, graph)
        },
    )


def read_graph(
    graph: dict[str, Any], object_info: dict[str, Any] | None
) -> dict[str, Node]:
    valid = {
        str(key): node
        for key, node in graph.items()
        if isinstance(node, dict) and isinstance(node.get("class_type"), str)
    }
    ids = _node_ids(valid)
    info = object_info if isinstance(object_info, dict) else {}
    return {key: _node(ids[key], raw, valid, info) for key, raw in valid.items()}

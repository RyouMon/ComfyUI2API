"""Allocate source sockets before binding the two ends of each LiteGraph link."""

from __future__ import annotations

from typing import Any

from comfyui2api.workflows.litegraph.graph import Node, Source
from comfyui2api.workflows.litegraph.specs import socket_type


def _outputs(node: Node, required: int) -> list[dict[str, Any]]:
    types = node.definition.get("output")
    names = node.definition.get("output_name")
    types = types if isinstance(types, list) else []
    names = names if isinstance(names, list) else []
    sockets = []
    for slot, raw in enumerate(types):
        kind = socket_type(raw)
        name = str(names[slot]) if slot < len(names) and names[slot] else kind
        sockets.append({"name": name, "type": kind, "links": [], "slot_index": slot})
    # Unknown or incompletely described nodes can still be wired by slot index.
    for slot in range(len(sockets), required):
        sockets.append(
            {"name": f"output_{slot}", "type": "*", "links": [], "slot_index": slot}
        )
    return sockets


class Wiring:
    def __init__(self, nodes: dict[str, Node]):
        required = {key: 0 for key in nodes}
        for node in nodes.values():
            for key, slot in node.sources.values():
                required[key] = max(required[key], slot + 1)
        self.nodes = nodes
        self.outputs = {
            key: _outputs(node, required[key]) for key, node in nodes.items()
        }
        self.links: list[list[Any]] = []

    def source_type(self, source: Source) -> str:
        key, slot = source
        return self.outputs[key][slot]["type"]

    def connect(
        self, source: Source, target_id: int, target_slot: int, input_type: str
    ) -> int:
        key, slot = source
        output = self.outputs[key][slot]
        kind = input_type if output["type"] == "*" else output["type"]
        link_id = len(self.links) + 1
        output["links"].append(link_id)
        self.links.append(
            [link_id, self.nodes[key].id, slot, target_id, target_slot, kind]
        )
        return link_id

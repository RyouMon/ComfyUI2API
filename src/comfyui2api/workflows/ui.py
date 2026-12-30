"""Convert ComfyUI API prompt graphs into valid LiteGraph UI workflows (v0.4).

ComfyUI reads this canvas from ``extra_data.extra_pnginfo.workflow`` when a
user opens or exports a submitted prompt. Keep this public entry point stable
for both direct callers and the ComfyUI client.
"""

from __future__ import annotations

import uuid
from typing import Any

from comfyui2api.workflows.litegraph.graph import Node, read_graph
from comfyui2api.workflows.litegraph.inputs import NodeInputs
from comfyui2api.workflows.litegraph.layout import Canvas, column_order
from comfyui2api.workflows.litegraph.links import Wiring


def _ui_node(
    node: Node,
    order: int,
    column: int,
    inputs: NodeInputs,
    outputs: list[dict],
    canvas: Canvas,
) -> dict[str, Any]:
    slots = max(len(inputs.sockets), len(outputs))
    position, size = canvas.place(column, slots, inputs.values)
    result: dict[str, Any] = {
        "id": node.id,
        "type": node.class_type,
        "pos": position,
        "size": size,
        "flags": {},
        "order": order,
        "mode": 0,
        "inputs": inputs.sockets,
        "outputs": outputs,
        "properties": {"Node name for S&R": node.class_type},
    }
    if node.title:
        result["title"] = node.title
    if inputs.values:
        result["widgets_values"] = inputs.values
    if inputs.named:
        result["widgets_values_named"] = inputs.named
    return result


def api_graph_to_ui_workflow(
    graph: dict[str, Any],
    object_info: dict[str, Any] | None = None,
    *,
    workflow_id: str | None = None,
) -> dict[str, Any]:
    """Build a LiteGraph v0.4 workflow dict from a ComfyUI API prompt graph."""
    nodes = read_graph(graph, object_info)
    wiring = Wiring(nodes)
    canvas = Canvas()
    rendered = []
    for order, (key, column) in enumerate(column_order(nodes)):
        node = nodes[key]
        inputs = NodeInputs(node, wiring)
        # Later consumers append their link IDs to these same output sockets.
        rendered.append(
            _ui_node(node, order, column, inputs, wiring.outputs[key], canvas)
        )

    return {
        "id": workflow_id or str(uuid.uuid4()),
        "revision": 0,
        "last_node_id": max((node.id for node in nodes.values()), default=0),
        "last_link_id": len(wiring.links),
        "nodes": rendered,
        "links": wiring.links,
        "groups": [],
        "config": {},
        "extra": {"ds": {"scale": 0.75, "offset": [80, 80]}},
        "version": 0.4,
    }

"""Convert ComfyUI API prompt graphs into valid LiteGraph UI workflows (v0.4).

ComfyUI's "Open workflow in new tab" and "Export workflow" actions read
``extra_data.extra_pnginfo.workflow`` and validate it against the LiteGraph v0.4
schema. Synthesizing that UI canvas from the exact submitted API graph guarantees
every ComfyUI2API task—whether from a frozen template, pasted custom API JSON,
or an image workflow—opens cleanly in ComfyUI with accurate wires and values.
"""

from __future__ import annotations

import copy
import re
import uuid
from typing import Any

_WIDGET_TYPES = {
    "INT",
    "FLOAT",
    "STRING",
    "BOOLEAN",
    "COMBO",
    "COMFY_DYNAMICCOMBO_V3",
}
_UPLOAD_OPTION_KEYS = ("image_upload", "video_upload", "audio_upload")
_FALLBACK_CONTROL_WIDGETS = {"seed", "noise_seed"}
_OPTION_KEY_RE = re.compile(r"^option(\d+)$")

_COL_X_STEP = 440
_ROW_Y_GAP = 48
_NODE_BASE_W = 340
_NODE_WIDE_W = 400
_NODE_HEADER_H = 54
_NODE_SLOT_H = 24
_NODE_WIDGET_H = 28


def _is_link(value: Any, graph: dict[str, Any]) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[1], int)
        and not isinstance(value[1], bool)
        and value[1] >= 0
        and str(value[0]) in graph
    )


def _node_id_map(graph: dict[str, Any]) -> dict[str, int]:
    """Assign stable positive integer LiteGraph IDs for every API node ID."""
    mapping: dict[str, int] = {}
    used: set[int] = set()
    non_int_keys: list[str] = []

    for raw_id in graph:
        key = str(raw_id)
        if key.isdigit() and int(key) > 0 and int(key) not in used:
            val = int(key)
            mapping[key] = val
            used.add(val)
        else:
            non_int_keys.append(key)

    next_id = max(used, default=0) + 1
    for key in sorted(non_int_keys):
        while next_id in used:
            next_id += 1
        mapping[key] = next_id
        used.add(next_id)
        next_id += 1
    return mapping


def _parse_input_spec(spec: Any) -> tuple[Any, dict[str, Any]]:
    if isinstance(spec, list) and spec:
        opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
        return spec[0], opts
    return spec, {}


def _is_widget_spec(spec_type: Any, spec_opts: dict[str, Any]) -> bool:
    if spec_opts.get("forceInput") or spec_opts.get("hidden"):
        return False
    return isinstance(spec_type, list) or spec_type in _WIDGET_TYPES


def _socket_type_name(spec_type: Any) -> str:
    if isinstance(spec_type, list):
        return "COMBO"
    if isinstance(spec_type, str) and spec_type:
        return spec_type
    return "*"


def _default_widget_value(spec_type: Any, spec_opts: dict[str, Any]) -> Any:
    if "default" in spec_opts:
        return copy.deepcopy(spec_opts["default"])
    if isinstance(spec_type, list):
        return spec_type[0] if spec_type else ""
    if spec_type == "COMBO":
        options = spec_opts.get("options")
        if isinstance(options, list) and options:
            first = options[0]
            return first.get("key", "") if isinstance(first, dict) else first
        return ""
    if spec_type == "COMFY_DYNAMICCOMBO_V3":
        options = spec_opts.get("options")
        if isinstance(options, list) and options and isinstance(options[0], dict):
            return options[0].get("key", "")
        return ""
    if spec_type == "INT":
        return 0
    if spec_type == "FLOAT":
        return 0.0
    if spec_type == "BOOLEAN":
        return False
    return ""


def _ordered_input_specs(node_def: dict[str, Any]) -> list[tuple[str, Any, dict[str, Any]]]:
    inputs_section = node_def.get("input") if isinstance(node_def.get("input"), dict) else {}
    order_section = node_def.get("input_order") if isinstance(node_def.get("input_order"), dict) else {}
    ordered: list[tuple[str, Any, dict[str, Any]]] = []
    seen: set[str] = set()

    for bucket in ("required", "optional"):
        bucket_specs = inputs_section.get(bucket)
        if not isinstance(bucket_specs, dict):
            continue
        names = order_section.get(bucket)
        key_list = list(names) if isinstance(names, list) else list(bucket_specs.keys())
        for name in bucket_specs:
            if name not in key_list:
                key_list.append(name)
        for name in key_list:
            if name in seen or name not in bucket_specs:
                continue
            seen.add(name)
            spec_type, spec_opts = _parse_input_spec(bucket_specs[name])
            ordered.append((name, spec_type, spec_opts))
    return ordered


def _expand_dynamic_combo(
    full_name: str,
    spec_opts: dict[str, Any],
    node_inputs: dict[str, Any],
    graph: dict[str, Any],
    *,
    inputs_out: list[dict[str, Any]],
    widgets_values: list[Any],
    widgets_named: dict[str, Any],
    consumed: set[str],
    pending_links: list[tuple[int, str, str, int]],
) -> None:
    consumed.add(full_name)
    raw = node_inputs.get(full_name)
    options = spec_opts.get("options") if isinstance(spec_opts.get("options"), list) else []
    default_key = options[0].get("key", "") if options and isinstance(options[0], dict) else ""

    if _is_link(raw, graph):
        slot_idx = len(inputs_out)
        inputs_out.append({"name": full_name, "type": "COMFY_DYNAMICCOMBO_V3", "widget": {"name": full_name}, "link": None})
        pending_links.append((slot_idx, full_name, str(raw[0]), raw[1]))
        selected_key = default_key
    else:
        inputs_out.append({"name": full_name, "type": "COMFY_DYNAMICCOMBO_V3", "widget": {"name": full_name}, "link": None})
        selected_key = raw if raw is not None else default_key

    widgets_values.append(copy.deepcopy(selected_key))
    widgets_named[full_name] = copy.deepcopy(selected_key)

    chosen = next(
        (opt for opt in options if isinstance(opt, dict) and opt.get("key") == selected_key),
        None,
    )
    if not chosen:
        return
    sub_inputs = chosen.get("inputs") if isinstance(chosen.get("inputs"), dict) else {}
    for bucket in ("required", "optional"):
        bucket_specs = sub_inputs.get(bucket)
        if not isinstance(bucket_specs, dict):
            continue
        for child_name, child_spec in bucket_specs.items():
            child_type, child_opts = _parse_input_spec(child_spec)
            child_full = f"{full_name}.{child_name}"
            if child_type == "COMFY_DYNAMICCOMBO_V3":
                _expand_dynamic_combo(
                    child_full,
                    child_opts,
                    node_inputs,
                    graph,
                    inputs_out=inputs_out,
                    widgets_values=widgets_values,
                    widgets_named=widgets_named,
                    consumed=consumed,
                    pending_links=pending_links,
                )
            else:
                consumed.add(child_full)
                child_val = node_inputs.get(child_full)
                sock_type = _socket_type_name(child_type)
                if _is_link(child_val, graph):
                    slot_idx = len(inputs_out)
                    entry: dict[str, Any] = {"name": child_full, "type": sock_type, "link": None}
                    if _is_widget_spec(child_type, child_opts):
                        entry["widget"] = {"name": child_full}
                        default_v = _default_widget_value(child_type, child_opts)
                        widgets_values.append(default_v)
                        widgets_named[child_full] = default_v
                    inputs_out.append(entry)
                    pending_links.append((slot_idx, child_full, str(child_val[0]), child_val[1]))
                elif _is_widget_spec(child_type, child_opts):
                    val = copy.deepcopy(child_val) if child_val is not None else _default_widget_value(child_type, child_opts)
                    inputs_out.append({"name": child_full, "type": sock_type, "widget": {"name": child_full}, "link": None})
                    widgets_values.append(val)
                    widgets_named[child_full] = val


def _extra_scalar_order(class_type: str, keys: list[str]) -> list[str]:
    if class_type == "CustomCombo":
        def sort_key(name: str) -> tuple[int, int, str]:
            if name == "choice":
                return (0, 0, name)
            if name == "index":
                return (1, 0, name)
            match = _OPTION_KEY_RE.match(name)
            if match:
                return (2, int(match.group(1)), name)
            return (3, 0, name)
        return sorted(keys, key=sort_key)
    return keys


def _topo_layers(graph: dict[str, Any]) -> tuple[dict[str, int], dict[str, int]]:
    """Compute column depth and topological order for left-to-right canvas layout."""
    deps: dict[str, set[str]] = {str(nid): set() for nid in graph}
    for raw_id, node in graph.items():
        nid = str(raw_id)
        inputs = node.get("inputs") if isinstance(node, dict) and isinstance(node.get("inputs"), dict) else {}
        for val in inputs.values():
            if _is_link(val, graph):
                src = str(val[0])
                if src != nid:
                    deps[nid].add(src)

    depth: dict[str, int] = {}
    visiting: set[str] = set()

    def get_depth(nid: str) -> int:
        if nid in depth:
            return depth[nid]
        if nid in visiting:
            return 0
        visiting.add(nid)
        d = max((get_depth(src) + 1 for src in deps[nid]), default=0)
        visiting.remove(nid)
        depth[nid] = d
        return d

    for nid in deps:
        get_depth(nid)

    ordered = sorted(deps.keys(), key=lambda k: (depth[k], len(deps[k]), int(k) if k.isdigit() else 10**9, k))
    order_map = {nid: idx for idx, nid in enumerate(ordered)}
    return depth, order_map


def api_graph_to_ui_workflow(
    graph: dict[str, Any],
    object_info: dict[str, Any] | None = None,
    *,
    workflow_id: str | None = None,
) -> dict[str, Any]:
    """Build a LiteGraph v0.4 workflow dict from a ComfyUI API prompt graph."""
    safe_graph = {str(k): v for k, v in graph.items() if isinstance(v, dict) and isinstance(v.get("class_type"), str)}
    obj_info = object_info if isinstance(object_info, dict) else {}
    id_map = _node_id_map(safe_graph)
    depth_map, order_map = _topo_layers(safe_graph)

    # First pass: inspect all output slots referenced by links so even unknown
    # node classes get enough output sockets to accept every wire cleanly.
    max_referenced_slot: dict[str, int] = {}
    for node in safe_graph.values():
        inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        for val in inputs.values():
            if _is_link(val, safe_graph):
                src = str(val[0])
                slot = val[1]
                if slot > max_referenced_slot.get(src, -1):
                    max_referenced_slot[src] = slot

    # Build output socket lists per node (indexed by API node ID)
    node_outputs: dict[str, list[dict[str, Any]]] = {}
    for nid, node in safe_graph.items():
        class_type = node["class_type"]
        node_def = obj_info.get(class_type) if isinstance(obj_info.get(class_type), dict) else None
        outputs: list[dict[str, Any]] = []
        if node_def:
            out_types = node_def.get("output") if isinstance(node_def.get("output"), list) else []
            out_names = node_def.get("output_name") if isinstance(node_def.get("output_name"), list) else []
            for idx, out_type in enumerate(out_types):
                name = str(out_names[idx]) if idx < len(out_names) and out_names[idx] else _socket_type_name(out_type)
                outputs.append({"name": name, "type": _socket_type_name(out_type), "links": [], "slot_index": idx})
        needed = max_referenced_slot.get(nid, -1) + 1
        while len(outputs) < needed:
            idx = len(outputs)
            outputs.append({"name": f"output_{idx}", "type": "*", "links": [], "slot_index": idx})
        node_outputs[nid] = outputs

    # Build nodes and collect link descriptors
    ui_nodes: dict[str, dict[str, Any]] = {}
    links: list[list[Any]] = []
    next_link_id = 1

    ordered_nids = sorted(safe_graph.keys(), key=lambda k: order_map[k])

    for nid in ordered_nids:
        node = safe_graph[nid]
        class_type = node["class_type"]
        node_def = obj_info.get(class_type) if isinstance(obj_info.get(class_type), dict) else None
        raw_inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        meta = node.get("_meta") if isinstance(node.get("_meta"), dict) else {}

        inputs_out: list[dict[str, Any]] = []
        widgets_values: list[Any] = []
        widgets_named: dict[str, Any] = {}
        consumed: set[str] = set()
        pending_links: list[tuple[int, str, str, int]] = []  # (target_slot, inp_name, src_nid, src_slot)

        if node_def:
            for inp_name, spec_type, spec_opts in _ordered_input_specs(node_def):
                if spec_type == "COMFY_DYNAMICCOMBO_V3":
                    _expand_dynamic_combo(
                        inp_name,
                        spec_opts,
                        raw_inputs,
                        safe_graph,
                        inputs_out=inputs_out,
                        widgets_values=widgets_values,
                        widgets_named=widgets_named,
                        consumed=consumed,
                        pending_links=pending_links,
                    )
                    continue

                if spec_opts.get("hidden"):
                    if inp_name in raw_inputs:
                        consumed.add(inp_name)
                        if _is_link(raw_inputs[inp_name], safe_graph):
                            slot_idx = len(inputs_out)
                            inputs_out.append({"name": inp_name, "type": _socket_type_name(spec_type), "link": None})
                            pending_links.append((slot_idx, inp_name, str(raw_inputs[inp_name][0]), raw_inputs[inp_name][1]))
                    continue

                is_widget = _is_widget_spec(spec_type, spec_opts)
                sock_type = _socket_type_name(spec_type)
                has_value = inp_name in raw_inputs
                raw_val = raw_inputs.get(inp_name)

                if has_value and _is_link(raw_val, safe_graph):
                    consumed.add(inp_name)
                    slot_idx = len(inputs_out)
                    entry: dict[str, Any] = {"name": inp_name, "type": sock_type, "link": None}
                    if is_widget:
                        entry["widget"] = {"name": inp_name}
                        default_v = _default_widget_value(spec_type, spec_opts)
                        widgets_values.append(default_v)
                        widgets_named[inp_name] = default_v
                        if spec_opts.get("control_after_generate"):
                            ctrl = raw_inputs.get("control_after_generate", "fixed")
                            widgets_values.append(ctrl)
                            widgets_named["control_after_generate"] = ctrl
                            consumed.add("control_after_generate")
                        if any(spec_opts.get(k) for k in _UPLOAD_OPTION_KEYS):
                            widgets_values.append("image")
                    inputs_out.append(entry)
                    pending_links.append((slot_idx, inp_name, str(raw_val[0]), raw_val[1]))
                elif is_widget:
                    consumed.add(inp_name)
                    val = copy.deepcopy(raw_val) if has_value and raw_val is not None else _default_widget_value(spec_type, spec_opts)
                    inputs_out.append({"name": inp_name, "type": sock_type, "widget": {"name": inp_name}, "link": None})
                    widgets_values.append(val)
                    widgets_named[inp_name] = val
                    if spec_opts.get("control_after_generate"):
                        ctrl = raw_inputs.get("control_after_generate", "fixed")
                        widgets_values.append(ctrl)
                        widgets_named["control_after_generate"] = ctrl
                        consumed.add("control_after_generate")
                    if any(spec_opts.get(k) for k in _UPLOAD_OPTION_KEYS):
                        widgets_values.append("image")
                else:
                    # Non-widget socket input (unconnected)
                    consumed.add(inp_name)
                    if spec_type != "COMFY_AUTOGROW_V3":
                        inputs_out.append({"name": inp_name, "type": sock_type, "link": None})

            # Handle any remaining dynamic inputs in raw_inputs (e.g. ComfyMathExpression
            # values.a, Autogrow images.image_0, or CustomCombo option1..option5).
            remaining_scalars: list[str] = []
            for key, raw_val in raw_inputs.items():
                if key in consumed:
                    continue
                if _is_link(raw_val, safe_graph):
                    src_nid = str(raw_val[0])
                    src_slot = raw_val[1]
                    src_outs = node_outputs.get(src_nid, [])
                    sock_type = src_outs[src_slot]["type"] if src_slot < len(src_outs) else "*"
                    slot_idx = len(inputs_out)
                    inputs_out.append({"name": key, "type": sock_type, "link": None})
                    pending_links.append((slot_idx, key, src_nid, src_slot))
                    consumed.add(key)
                else:
                    remaining_scalars.append(key)

            for key in _extra_scalar_order(class_type, remaining_scalars):
                val = copy.deepcopy(raw_inputs[key])
                widgets_values.append(val)
                widgets_named[key] = val
        else:
            # Offline / mock fallback (no object_info available)
            scalar_keys: list[str] = []
            for key, raw_val in raw_inputs.items():
                if _is_link(raw_val, safe_graph):
                    slot_idx = len(inputs_out)
                    inputs_out.append({"name": key, "type": "*", "link": None})
                    pending_links.append((slot_idx, key, str(raw_val[0]), raw_val[1]))
                else:
                    scalar_keys.append(key)
            for key in _extra_scalar_order(class_type, scalar_keys):
                if key == "control_after_generate":
                    continue
                val = copy.deepcopy(raw_inputs[key])
                widgets_values.append(val)
                widgets_named[key] = val
                if key in _FALLBACK_CONTROL_WIDGETS and isinstance(val, int) and not isinstance(val, bool):
                    ctrl = raw_inputs.get("control_after_generate", "fixed")
                    widgets_values.append(ctrl)
                    widgets_named["control_after_generate"] = ctrl

        # Materialize links now that inputs_out indices are finalized
        target_int_id = id_map[nid]
        for target_slot, _inp_name, src_nid, src_slot in pending_links:
            src_int_id = id_map[src_nid]
            src_outs = node_outputs[src_nid]
            out_type = src_outs[src_slot]["type"] if src_slot < len(src_outs) else "*"
            in_type = inputs_out[target_slot]["type"]
            link_type = out_type if out_type != "*" else in_type
            link_id = next_link_id
            next_link_id += 1
            inputs_out[target_slot]["link"] = link_id
            src_outs[src_slot]["links"].append(link_id)
            links.append([link_id, src_int_id, src_slot, target_int_id, target_slot, link_type])

        # Estimate readable node dimensions
        has_long_text = any(isinstance(v, str) and len(v) > 80 for v in widgets_values)
        node_w = _NODE_WIDE_W if has_long_text else _NODE_BASE_W
        slot_rows = max(len(inputs_out), len(node_outputs[nid]))
        node_h = max(90, _NODE_HEADER_H + slot_rows * _NODE_SLOT_H + min(len(widgets_values), 16) * _NODE_WIDGET_H)
        if has_long_text:
            node_h += 80

        ui_node: dict[str, Any] = {
            "id": target_int_id,
            "type": class_type,
            "pos": [0, 0],
            "size": [node_w, node_h],
            "flags": {},
            "order": order_map[nid],
            "mode": 0,
            "inputs": inputs_out,
            "outputs": node_outputs[nid],
            "properties": {"Node name for S&R": class_type},
        }
        title = meta.get("title")
        if isinstance(title, str) and title.strip():
            ui_node["title"] = title.strip()
        if widgets_values:
            ui_node["widgets_values"] = widgets_values
        if widgets_named:
            ui_node["widgets_values_named"] = widgets_named
        ui_nodes[nid] = ui_node

    # Assign non-overlapping left-to-right positions grouped by topological column
    columns: dict[int, list[str]] = {}
    for nid in ordered_nids:
        columns.setdefault(depth_map[nid], []).append(nid)
    for col_idx, nids in sorted(columns.items()):
        x = col_idx * _COL_X_STEP
        y = 0
        for nid in nids:
            ui_nodes[nid]["pos"] = [x, y]
            y += int(ui_nodes[nid]["size"][1]) + _ROW_Y_GAP

    return {
        "id": workflow_id or str(uuid.uuid4()),
        "revision": 0,
        "last_node_id": max(id_map.values(), default=0),
        "last_link_id": next_link_id - 1,
        "nodes": [ui_nodes[nid] for nid in ordered_nids],
        "links": links,
        "groups": [],
        "config": {},
        "extra": {
            "ds": {"scale": 0.75, "offset": [80, 80]},
        },
        "version": 0.4,
    }

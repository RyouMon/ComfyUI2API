from comfyui2api.workflows.litegraph.specs import ordered_inputs


def test_should_append_unlisted_inputs_once_when_order_is_incomplete():
    definition = {
        "input": {
            "required": {"a": ["STRING"], "b": [["red", "blue"]]},
            "optional": {"c": ["IMAGE"]},
        },
        "input_order": {"required": ["b", "b", "unknown"]},
    }
    specs = list(ordered_inputs(definition))
    assert [s.name for s in specs] == ["b", "a", "c"]
    assert specs[0].default() == "red" and not specs[-1].is_widget

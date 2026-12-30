from comfyui2api.workflows.litegraph.graph import read_graph
from comfyui2api.workflows.litegraph.links import Wiring


def test_should_infer_type_from_target_when_output_metadata_is_missing():
    nodes = read_graph(
        {
            "1": {"class_type": "Load"},
            "2": {"class_type": "Save", "inputs": {"a": ["1", 2]}},
        },
        None,
    )
    wiring = Wiring(nodes)
    assert wiring.connect(("1", 2), 2, 0, "IMAGE") == 1
    assert wiring.links == [[1, 1, 2, 2, 0, "IMAGE"]]
    assert wiring.outputs["1"][2]["links"] == [1]

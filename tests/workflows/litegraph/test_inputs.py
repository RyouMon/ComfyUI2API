from comfyui2api.workflows.litegraph.graph import read_graph
from comfyui2api.workflows.litegraph.inputs import NodeInputs
from comfyui2api.workflows.litegraph.links import Wiring


def test_should_separate_widget_values_from_links_when_building_inputs():
    graph = {
        "1": {"class_type": "Load"},
        "2": {"class_type": "Save", "inputs": {"image": ["1", 0], "label": "cat"}},
    }
    info = {"Save": {"input": {"required": {"image": ["IMAGE"], "label": ["STRING"]}}}}
    nodes = read_graph(graph, info)
    inputs = NodeInputs(nodes["2"], Wiring(nodes))
    assert inputs.named["label"] == "cat"
    assert inputs.sockets[0]["link"] == 1 and inputs.sockets[0]["type"] == "IMAGE"

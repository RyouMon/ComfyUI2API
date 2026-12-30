from comfyui2api.workflows.litegraph.graph import read_graph


def test_should_allocate_unique_ids_when_numeric_keys_collide():
    graph = {
        key: {"class_type": "T", "inputs": {"skip": ["1", False], "link": ["1", 0]}}
        for key in ["1", "01", "node"]
    }
    nodes = read_graph(graph, None)
    assert [n.id for n in nodes.values()] == [1, 2, 3]
    assert nodes["node"].sources == {"link": ("1", 0)}

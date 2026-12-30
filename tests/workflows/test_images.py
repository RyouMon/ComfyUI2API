from comfyui2api.workflows.images import build_image_graph
from tests.support.factories import image_request


def test_should_execute_only_output_dependencies_when_graph_includes_preview_nodes():
    request = image_request(seed=2)
    graph = request["workflow_api_json"]
    graph["99"] = {"class_type": "PreviewImage", "inputs": {"images": ["1", 0]}}
    built, meta = build_image_graph(request, {}, "task", index=1)
    assert set(built) == {"1", "2"} and "99" in graph
    assert built["1"]["inputs"]["seed"] == meta["seed"] == 3

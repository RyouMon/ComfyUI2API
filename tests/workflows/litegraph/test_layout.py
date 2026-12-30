from comfyui2api.workflows.litegraph.layout import Canvas


def test_should_stack_nodes_without_overlap_when_long_text_expands_widget():
    canvas = Canvas()
    first, size = canvas.place(1, 2, ["x" * 81])
    second, _ = canvas.place(1, 1, [])
    other, _ = canvas.place(2, 1, [])
    assert second[1] > first[1] + size[1] and other[1] == 0
    assert first[0] == second[0] < other[0]

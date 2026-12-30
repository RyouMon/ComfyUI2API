from __future__ import annotations

import pytest

from scripts.quality.boundaries import violations
from scripts.quality.graph import cycle_edges, python_graph
from tests.support.quality import write


def test_should_resolve_imports_when_scanning_nested_relative_and_absolute_imports(
    tmp_path,
):
    base = "src/comfyui2api/"
    a, b, c = (
        base + name
        for name in ("api/routes.py", "generation/jobs.py", "persistence/storage.py")
    )
    write(tmp_path, a, "from ..generation import jobs\n")
    write(
        tmp_path,
        b,
        "class Job:\n    async def get(self):\n        from ..persistence import storage\n        import fastapi\n",
    )
    write(tmp_path, c, "import comfyui2api.api.routes as routes\nimport sqlite3\n")
    graph, functions = python_graph(tmp_path)
    assert graph == {a: {b}, b: {c, "fastapi"}, c: {a, "sqlite3"}}
    assert functions == {
        f"{b}::Job.get": {
            "functionLines": 3,
            "cognitiveComplexity": 0,
            "cyclomaticComplexity": 1,
            "nestingDepth": 0,
        }
    }
    edges = cycle_edges(graph)
    assert edges == {f"{a} -> {b}", f"{b} -> {c}", f"{c} -> {a}"}
    assert violations(graph) == ([], sorted([f"{b} -> fastapi", f"{c} -> {a}"]))
    graph[a].add(c)
    assert cycle_edges(graph) - edges == {f"{a} -> {c}"}


def test_should_raise_error_when_local_import_is_unresolved(tmp_path):
    write(tmp_path, "src/comfyui2api/api/routes.py", "from ..missing import api\n")
    with pytest.raises(ValueError, match="unresolved local import"):
        python_graph(tmp_path)

from __future__ import annotations

from scripts.quality.graph import python_graph
from scripts.quality.ratchet import (
    BASELINE,
    LIMITS,
    check,
    measure,
)
from scripts.quality.report import file_warnings, metric_summary
from tests.support.quality import commit_baseline, snapshot, write


def test_should_only_warn_when_file_length_exceeds_threshold(tmp_path):
    name = "src/comfyui2api/core/constants.py"
    commit_baseline(tmp_path, snapshot())
    original = (tmp_path / BASELINE).read_bytes()
    for count, level in [
        (500, None),
        (501, "large"),
        (1000, "large"),
        (1001, "very large"),
        (1, None),
    ]:
        write(tmp_path, name, "\n".join(f"VALUE_{i} = {i}" for i in range(count)))
        graph, functions = python_graph(tmp_path)
        warnings = file_warnings(tmp_path, graph)
        assert warnings == (
            [f"Warning: {level} file: {name} ({count} lines)"] if level else []
        )
        current = measure(graph, functions)
        assert current == snapshot()
        for tighten in (False, True):
            assert not check(tmp_path, current, base="HEAD", tighten=tighten)
            assert (tmp_path / BASELINE).read_bytes() == original


def test_should_use_nearest_rank_when_summarizing_multiple_metrics_per_function():
    functions = {
        f"src/example.py::f{i}": {**LIMITS, "functionLines": i} for i in range(1, 100)
    }
    functions["frontend/src/example.ts::f"] = {
        key: value + 1 for key, value in LIMITS.items()
    }
    summary = metric_summary(functions)
    assert "Frontend: functions=1, above at least one limit=1" in summary
    assert "All: functions=100, above at least one limit=1" in summary
    assert "  functionLines: p90=90, p95=95, p99=99, max=101, above 100=1" in summary

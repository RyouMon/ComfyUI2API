from __future__ import annotations

import json

import pytest

from scripts.quality.graph import python_graph
from scripts.quality.ratchet import (
    BASELINE,
    LIMITS,
    check,
    measure,
    regressions,
)
from scripts.quality.report import file_warnings
from tests.support.quality import commit_baseline, snapshot, write


@pytest.mark.parametrize(("rule", "limit"), LIMITS.items())
def test_should_reject_only_increases_when_comparing_each_metric_to_its_limit(
    rule, limit
):
    def measured(**sizes):
        return measure(
            {}, {name: {**LIMITS, rule: size} for name, size in sizes.items()}
        )

    assert measured(small=limit) == snapshot()
    old = measured(existing=limit + 1)
    new = measured(existing=limit + 2, added=limit + 1)
    assert regressions(old, new) == [
        f"{rule}: existing ({limit + 2} > {limit + 1})",
        f"{rule}: added ({limit + 1} > {limit})",
    ]
    assert not regressions(new, old)
    with pytest.raises(ValueError, match="limits"):
        regressions(old, snapshot(limits={**LIMITS, rule: limit + 1}))


def test_should_prevent_restoring_exceptions_when_baseline_has_tightened(tmp_path):
    old = snapshot(functionLines={"old::f": 140}, cycleEdges=["a -> b"])
    commit_baseline(tmp_path, old)
    new = snapshot(functionLines={"old::f": 110})
    assert check(tmp_path, new, base="HEAD", tighten=False)
    assert not check(tmp_path, new, base="HEAD", tighten=True)
    saved = tmp_path / BASELINE
    assert json.loads(saved.read_text()) == new
    assert not check(tmp_path, new, base="HEAD", tighten=False)
    commit_baseline(tmp_path, new)
    saved.write_text(json.dumps(old))
    errors = check(tmp_path, old, base="HEAD", tighten=True)
    assert len(errors) == 2
    assert all("weakened" in error for error in errors)
    assert json.loads(saved.read_text()) == old


def test_should_reject_regressions_when_long_file_introduces_cycles_and_branches(
    tmp_path,
):
    core = "src/comfyui2api/core/helper.py"
    api = "src/comfyui2api/api/route.py"
    write(
        tmp_path,
        core,
        "# comment\n" * 1100
        + "from ..api import route\ndef work(x):\n"
        + "    if x: return\n" * 16,
    )
    write(tmp_path, api, "from ..core import helper\n")
    graph, functions = python_graph(tmp_path)
    assert len(file_warnings(tmp_path, graph)) == 1
    current = measure(graph, functions)
    assert not current["functionLines"]
    assert current["cyclomaticComplexity"] == {core + "::work": 17}
    assert current["cognitiveComplexity"] == {core + "::work": 16}
    assert current["forbiddenImports"] == [f"{core} -> {api}"]
    assert current["cycleEdges"] == sorted([f"{core} -> {api}", f"{api} -> {core}"])
    assert len(regressions(snapshot(), current)) == 5


def test_should_reject_new_edges_when_another_metric_improves(tmp_path):
    old = snapshot(functionLines={"file::f": 120}, forbiddenImports=["a -> b"])
    commit_baseline(tmp_path, old)
    current = snapshot(
        cyclomaticComplexity={"file::f": 16}, forbiddenImports=["a -> c"]
    )
    errors = check(tmp_path, current, base="HEAD", tighten=True)
    assert errors == [
        "cyclomaticComplexity: file::f (16 > 15)",
        "forbiddenImports: a -> c",
    ]
    assert json.loads((tmp_path / BASELINE).read_text()) == old


def test_should_reject_legacy_fields_when_validating_a_baseline():
    with pytest.raises(ValueError, match="schema"):
        regressions(snapshot(schema=1), snapshot())
    with pytest.raises(ValueError, match="schema"):
        regressions(snapshot(), snapshot(fileLines={"file": 1001}))

"""Exercise the gate on small source trees, independent of current production debt."""
import json
import subprocess

import pytest

from scripts.quality.boundaries import violations
from scripts.quality.graph import cycle_edges, python_graph
from scripts.quality.ratchet import (
    BASELINE,
    LIMITS,
    SCHEMA,
    check,
    measure,
    regressions,
)
from scripts.quality.report import file_warnings, metric_summary


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def snapshot(**overrides):
    return {
        "schema": SCHEMA,
        "limits": LIMITS.copy(),
        **{rule: {} for rule in LIMITS},
        "cycleEdges": [],
        "forbiddenImports": [],
        "legacyPaths": [],
        **overrides,
    }


def test_explicit_python_graph_with_relative_local_and_absolute_imports(tmp_path):
    base = "src/media_gateway/"
    a, b, c = (base + name for name in ("api/routes.py", "generation/jobs.py", "storage.py"))
    write(tmp_path, a, "from ..generation import jobs\n")
    write(tmp_path, b, "class Job:\n    async def get(self):\n        from .. import storage\n        import fastapi\n")
    write(tmp_path, c, "import media_gateway.api.routes as routes\nimport sqlite3\n")
    graph, functions = python_graph(tmp_path)
    assert graph == {a: {b}, b: {c, "fastapi"}, c: {a, "sqlite3"}}
    assert functions == {f"{b}::Job.get": {
        "functionLines": 3, "cognitiveComplexity": 0, "cyclomaticComplexity": 1, "nestingDepth": 0,
    }}
    edges = cycle_edges(graph)
    assert edges == {f"{a} -> {b}", f"{b} -> {c}", f"{c} -> {a}"}
    assert violations(graph) == ([c], sorted([f"{b} -> fastapi", f"{c} -> {a}"]))
    graph[a].add(c)
    assert cycle_edges(graph) - edges == {f"{a} -> {c}"}


def test_unknown_internal_python_import_is_an_error(tmp_path):
    write(tmp_path, "src/media_gateway/api/routes.py", "from ..missing import api\n")
    with pytest.raises(ValueError, match="unresolved local import"):
        python_graph(tmp_path)


@pytest.mark.parametrize(("source", "target"), [
    ("src/comfyui2api_contract/models.py", "src/media_gateway/config.py"),
    ("src/media_gateway/mcp/server.py", "src/media_gateway/api/public.py"),
    ("src/media_gateway/workflows/bindings.py", "src/media_gateway/storage.py"),
    ("src/media_gateway/api/request.py", "sqlite3"),
    ("frontend/src/lib/helpers.ts", "frontend/src/features/chat/store.ts"),
    ("frontend/src/components/ui/button.tsx", "frontend/src/components/ModelEditor.tsx"),
    ("frontend/src/components/ui/button.tsx", "frontend/src/lib/chat-store.ts"),
    ("frontend/src/features/chat/view.tsx", "frontend/src/features/models/form.tsx"),
])
def test_forbidden_layer_edges(source, target):
    graph = {source: {target}}
    if "/" in target:
        graph[target] = set()
    assert violations(graph)[1] == [f"{source} -> {target}"]


def test_new_flat_modules_fail_independently_of_function_metrics():
    flat = ["frontend/src/components/New.tsx", "src/media_gateway/new.py"]
    paths, _ = violations({path: set() for path in flat + [
        "frontend/src/features/chat/Composer.tsx", "src/media_gateway/generation/jobs.py",
    ]})
    assert paths == flat
    assert len(regressions(snapshot(), snapshot(legacyPaths=paths))) == 2


@pytest.mark.parametrize(("rule", "limit"), LIMITS.items())
def test_each_function_metric_is_inclusive_and_has_its_own_ratchet(rule, limit):
    def measured(**sizes):
        return measure({}, {name: {**LIMITS, rule: size} for name, size in sizes.items()})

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


def commit_baseline(tmp_path, data):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    if not (tmp_path / ".git").exists():
        git("init", "-q")
    write(tmp_path, BASELINE, json.dumps(data))
    git("add", BASELINE)
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false",
        "commit", "-qm", "baseline")


def test_ratchet_tightens_and_cannot_restore_or_raise_a_tracked_exception(tmp_path):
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


def test_file_size_only_warns_and_never_requires_a_baseline_change(tmp_path):
    name = "src/media_gateway/core/constants.py"
    commit_baseline(tmp_path, snapshot())
    original = (tmp_path / BASELINE).read_bytes()
    for count, level in [(500, None), (501, "large"), (1000, "large"), (1001, "very large"), (1, None)]:
        write(tmp_path, name, "\n".join(f"VALUE_{i} = {i}" for i in range(count)))
        graph, functions = python_graph(tmp_path)
        warnings = file_warnings(tmp_path, graph)
        assert warnings == ([f"Warning: {level} file: {name} ({count} lines)"] if level else [])
        current = measure(graph, functions)
        assert current == snapshot()
        for tighten in (False, True):
            assert not check(tmp_path, current, base="HEAD", tighten=tighten)
            assert (tmp_path / BASELINE).read_bytes() == original


def test_long_file_still_blocks_new_cycles_forbidden_imports_and_complex_functions(tmp_path):
    core = "src/media_gateway/core/helper.py"
    api = "src/media_gateway/api/route.py"
    write(tmp_path, core, "# comment\n" * 1100 + "from ..api import route\ndef work(x):\n" + "    if x: return\n" * 16)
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


def test_shorter_function_cannot_pay_for_more_branches_or_new_edges(tmp_path):
    old = snapshot(functionLines={"file::f": 120}, forbiddenImports=["a -> b"])
    commit_baseline(tmp_path, old)
    current = snapshot(cyclomaticComplexity={"file::f": 16}, forbiddenImports=["a -> c"])
    errors = check(tmp_path, current, base="HEAD", tighten=True)
    assert errors == ["cyclomaticComplexity: file::f (16 > 15)", "forbiddenImports: a -> c"]
    assert json.loads((tmp_path / BASELINE).read_text()) == old


def test_old_schema_or_file_allowances_cannot_be_restored():
    with pytest.raises(ValueError, match="schema"):
        regressions(snapshot(schema=1), snapshot())
    with pytest.raises(ValueError, match="schema"):
        regressions(snapshot(), snapshot(fileLines={"file": 1001}))


def test_metric_summary_uses_nearest_rank_and_counts_each_function_once():
    functions = {f"src/example.py::f{i}": {**LIMITS, "functionLines": i} for i in range(1, 100)}
    functions["frontend/src/example.ts::f"] = {key: value + 1 for key, value in LIMITS.items()}
    summary = metric_summary(functions)
    assert "Frontend: functions=1, above at least one limit=1" in summary
    assert "All: functions=100, above at least one limit=1" in summary
    assert "  functionLines: p90=90, p95=95, p99=99, max=101, above 100=1" in summary

"""Build source graphs without importing the application or running frontend code."""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path

from .layout import frozen_source
from .python_metrics import measure_functions

Graph = dict[str, set[str]]
Functions = dict[str, dict[str, int]]
SCRIPT = Path(__file__).resolve().parents[2] / "frontend/scripts/architecture.mjs"


def _module(path: str) -> str:
    name = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
    return name.removesuffix(".__init__")


def _imports(tree: ast.AST, package: str, modules: dict[str, str]):
    """Resolve explicit imports including local imports inside functions and type guards."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = node.module or ""
            if node.level:
                parents = package.split(".")
                if node.level > len(parents):
                    raise ValueError(
                        f"relative import outside {package} at line {node.lineno}"
                    )
                prefix = ".".join(
                    parents[: len(parents) + 1 - node.level]
                    + ([prefix] if prefix else [])
                )
            for alias in node.names:
                child = f"{prefix}.{alias.name}"
                # 'from . import tasks' denotes the module, 'from .tasks import X' a symbol.
                yield child if child in modules else prefix


def python_graph(root: Path) -> tuple[Graph, Functions]:
    paths = sorted(p.relative_to(root).as_posix() for p in (root / "src").rglob("*.py"))
    modules = {_module(path): path for path in paths}
    if not paths or len(paths) != len(modules):
        raise ValueError("no Python sources or ambiguous module/package names in src")
    packages = {name.split(".")[0] for name in modules}
    graph: Graph = {}
    functions = {}
    for path in paths:
        module = _module(path)
        package = module if path.endswith("/__init__.py") else module.rpartition(".")[0]
        source = (root / path).read_bytes()
        tree = ast.parse(source, filename=path)
        if not frozen_source(Path(path), source):
            functions.update(measure_functions(path, source, tree))
        targets = set()
        for name in _imports(tree, package, modules):
            top = name.split(".")[0]
            if name in modules:
                targets.add(modules[name])
            elif top in {"comfyui2api_contract", "media_gateway"}:
                raise ValueError(f"ARCH004 {path}: removed package {name}")
            elif top in packages:
                raise ValueError(f"{path}: unresolved local import {name}")
            elif top in {"fastapi", "starlette", "sqlite3", "uvicorn", "httpx"}:
                targets.add(top)
        graph[path] = targets
    return graph, functions


def frontend_graph(root: Path) -> tuple[Graph, Functions]:
    result = subprocess.run(
        ["node", str(SCRIPT), str(root / "frontend")],
        check=False,
        capture_output=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise ValueError(result.stderr.strip())
    payload = json.loads(result.stdout)
    if not payload["graph"]:
        raise ValueError("no frontend sources")
    return {path: set(edges) for path, edges in payload["graph"].items()}, payload[
        "functions"
    ]


def scan(root: Path) -> tuple[Graph, Functions]:
    graph, functions = python_graph(root)
    frontend, frontend_functions = frontend_graph(root)
    return graph | frontend, functions | frontend_functions


def cycle_edges(graph: Graph) -> set[str]:
    """Record the exact edges in cycles. New shortcuts inside old cycles count too."""
    reachable = {}
    for source in graph:
        seen = set()
        pending = list(graph[source])
        while pending:
            item = pending.pop()
            if item not in seen:
                seen.add(item)
                pending.extend(graph.get(item, ()))
        reachable[source] = seen
    return {
        f"{source} -> {target}"
        for source, targets in graph.items()
        for target in targets
        if source in reachable.get(target, ())
    }

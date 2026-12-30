"""Check test definitions statically, then compare them with pytest's actual collection."""

from __future__ import annotations

import ast
import re
from pathlib import Path

Function = ast.FunctionDef | ast.AsyncFunctionDef
_NAME = re.compile(r"test_[a-z0-9]+(?:_[a-z0-9]+)*\Z")


def valid_name(name: str) -> bool:
    if not _NAME.fullmatch(name):
        return False
    words = name.split("_")
    if words.count("should") != 1 or words.count("when") != 1:
        return False
    should, when = words.index("should"), words.index("when")
    return should + 1 < when < len(words) - 1


def _placeholder(node: Function) -> bool:
    for statement in node.body:
        if isinstance(statement, ast.Pass):
            continue
        if isinstance(statement, ast.Expr) and isinstance(
            statement.value, ast.Constant
        ):
            continue
        if isinstance(statement, ast.Assert) and isinstance(
            statement.test, ast.Constant
        ):
            continue
        return False
    return True


def definitions(scope: ast.Module | ast.ClassDef, prefix: str = ""):
    for node in scope.body:
        if isinstance(node, ast.ClassDef):
            yield from definitions(node, f"{prefix}{node.name}::")
        elif isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) and node.name.startswith("test"):
            yield prefix + node.name, node


def inspect_names(path: str, tree: ast.Module) -> tuple[set[str], list[str]]:
    expected = set()
    errors = []
    for qualified, node in definitions(tree):
        where = f"{path}:{node.lineno} {qualified}"
        if not valid_name(node.name):
            errors.append(
                f"TEST005 {where} expected test_[subject_]should_behavior_when_condition"
            )
        if qualified in expected:
            errors.append(f"TEST007 {where} duplicate definition")
        if _placeholder(node):
            errors.append(f"TEST008 {where} empty or constant test")
        expected.add(qualified)
    return expected, errors


def collection_errors(root: Path, nodeids: list[str]) -> list[str]:
    """Check every definition even in files that pytest failed to discover."""
    expected = set()
    for path in (root / "tests").rglob("test_*.py"):
        rel = path.relative_to(root).as_posix()
        names, _ = inspect_names(rel, ast.parse(path.read_bytes(), filename=rel))
        expected.update(f"{rel}::{name}" for name in names)
    actual = {nodeid.split("[", 1)[0] for nodeid in nodeids}
    return [
        f"TEST009 {item} {'not collected' if item in expected else 'unexpected collection'}"
        for item in sorted(expected ^ actual)
    ]

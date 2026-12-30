"""One canonical test path per module. Supports pytest, unittest and async definitions."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

from .layout import APP, frozen_source
from .pytest_rules import inspect_names


def targets(root: Path) -> dict[str, str]:
    result = {}
    for source in (APP, Path("scripts")):
        for path in sorted((root / source).rglob("*.py")):
            rel = path.relative_to(root / source)
            if rel.name == "__init__.py" or (
                source == APP and rel == Path("__main__.py")
            ):
                continue
            if frozen_source(path.relative_to(root), path.read_bytes()):
                continue
            folder = rel.parent if source == APP else source / rel.parent
            target = (Path("tests") / folder / f"test_{rel.name}").as_posix()
            if target in result:
                raise ValueError(f"TEST004 ambiguous source for {target}")
            result[target] = path.relative_to(root).as_posix()
    if (root / "toonflow/mediaGateway.ts").exists():
        result["tests/toonflow/test_media_gateway.py"] = "toonflow/mediaGateway.ts"
    return result


def _test_imports(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if (
                node.module
                and not node.level
                and node.module.split(".")[0] not in {"tests", "support"}
            ):
                if not node.module.startswith("test_"):
                    continue
            names = [node.module or "", *(alias.name for alias in node.names)]
        else:
            continue
        for name in names:
            if any(part.startswith("test_") for part in name.split(".")):
                yield node.lineno, name


def _inspect(path: Path, name: str, paired: bool) -> list[str]:
    tree = ast.parse(path.read_bytes(), filename=name)
    errors = [
        f"TEST006 {name}:{line} move shared helpers out of {module}"
        for line, module in _test_imports(tree)
    ]
    definitions, issues = inspect_names(name, tree)
    errors.extend(issues)
    helper = name.startswith("tests/support/") or path.name in {
        "conftest.py",
        "__init__.py",
    }
    if helper and not definitions and not path.name.startswith("test_"):
        return errors
    if not path.name.startswith("test_"):
        errors.append(f"TEST001 {name} expected test_<module>.py")
    elif not paired:
        errors.append(f"TEST004 {name} orphan test or wrong directory")
    if not definitions:
        errors.append(f"TEST008 {name} no test definitions")
    return errors


def check_tests(root: Path) -> list[str]:
    expected = targets(root)
    errors = []
    for path in sorted((root / "tests").rglob("*.py")):
        name = path.relative_to(root).as_posix()
        errors.extend(_inspect(path, name, expected.pop(name, None) is not None))
    errors.extend(
        f"TEST003 {source} missing {test}" for test, source in expected.items()
    )
    if (root / "frontend").is_dir():
        result = subprocess.run(
            ["node", "scripts/test-rules.mjs", "--check"],
            cwd=root / "frontend", capture_output=True, encoding="utf-8",
        )
        if result.returncode:
            errors.append(result.stderr.strip() or "frontend test layout check failed")
    return errors

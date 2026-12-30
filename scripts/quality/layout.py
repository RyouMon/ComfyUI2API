"""Enforce the single backend namespace and check immutable upstream files."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

APP = Path("src/comfyui2api")
VENDORED = APP / "prompting/magi2/upstream"
PINNED = json.loads(Path(__file__).with_name("vendor.json").read_text(encoding="utf-8"))


def frozen_source(path: Path, source: bytes) -> bool:
    """Only the exact, approved third-party sources bypass first-party metrics."""
    if not path.is_relative_to(VENDORED):
        return False
    name = path.relative_to(VENDORED).as_posix()
    return (
        PINNED.get(name) == hashlib.sha256(source.replace(b"\r\n", b"\n")).hexdigest()
    )


def _passive_init(path: Path) -> bool:
    tree = ast.parse(path.read_bytes(), filename=str(path))
    return not tree.body or (
        len(tree.body) == 1 and ast.get_docstring(tree) is not None
    )


def _entrypoint(path: Path) -> bool:
    """The unpaired module launcher may only start the ASGI app."""
    tree = ast.parse(path.read_bytes(), filename=str(path))
    if len(tree.body) != 2:
        return False
    imports, main = tree.body
    if ast.unparse(imports) != "import uvicorn" or not isinstance(main, ast.If):
        return False
    if (
        ast.unparse(main.test) != "__name__ == '__main__'"
        or main.orelse
        or len(main.body) != 1
    ):
        return False
    call = main.body[0]
    if not isinstance(call, ast.Expr) or not isinstance(call.value, ast.Call):
        return False
    launch = call.value
    return (
        ast.unparse(launch.func) == "uvicorn.run"
        and len(launch.args) == 1
        and ast.unparse(launch.args[0]) == "'comfyui2api.main:app'"
        and all(isinstance(kw.value, ast.Constant) for kw in launch.keywords)
    )


def check_layout(root: Path) -> list[str]:
    errors = []
    package = root / APP
    if not (package / "__init__.py").is_file():
        errors.append(f"ARCH005 missing {APP.as_posix()}/__init__.py")
    for path in sorted((root / "src").iterdir()):
        if path.name not in {APP.name, "__pycache__", "comfyui2api.egg-info"}:
            errors.append(f"ARCH005 unexpected source root src/{path.name}")
    for directory in (package, root / "scripts"):
        for path in sorted(directory.rglob("*.py")):
            name = path.relative_to(root).as_posix()
            if not (path.parent / "__init__.py").is_file() and directory == package:
                errors.append(f"ARCH006 missing package initializer for {name}")
            if path.name == "__init__.py" and not _passive_init(path):
                errors.append(f"ARCH007 non-empty package initializer {name}")
            if path == package / "__main__.py" and not _entrypoint(path):
                errors.append(f"ARCH007 unexpected code in {name}")
    vendor = root / VENDORED
    for name in PINNED:
        path = vendor / name
        if not path.is_file() or not frozen_source(VENDORED / name, path.read_bytes()):
            errors.append(f"ARCH008 changed or missing pinned MAGI-2 file {name}")
    for path in sorted(vendor.rglob("*")):
        if (
            path.is_file()
            and "__pycache__" not in path.parts
            and path.relative_to(vendor).as_posix() not in PINNED
        ):
            errors.append(
                f"ARCH008 unapproved vendor file {path.relative_to(root).as_posix()}"
            )
    return errors

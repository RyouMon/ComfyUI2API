"""Constrain file references shared by workflow selection and media processing."""
from pathlib import Path
from typing import Any

from .exceptions import MediaInputError


def inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def task_input_path(task_dir: Path, reference: dict[str, Any]) -> Path:
    relative = Path(str(reference.get("path") or ""))
    path = (task_dir / relative).resolve()
    if not inside(path, task_dir) or not path.is_file():
        raise MediaInputError("任务输入文件不存在或超出任务目录")
    return path

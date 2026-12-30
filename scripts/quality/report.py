"""Non-blocking diagnostics for the architecture check."""

from __future__ import annotations

from math import ceil
from pathlib import Path

from .graph import Functions, Graph
from .ratchet import LIMITS

LARGE_FILE = 500
VERY_LARGE_FILE = 1000


def file_warnings(root: Path, graph: Graph) -> list[str]:
    """Use physical lines only for review hints, independently of function debt."""
    sizes = []
    for name in graph:
        lines = len((root / name).read_bytes().splitlines())
        if lines > LARGE_FILE:
            sizes.append((lines, name))

    warnings = []
    for lines, name in sorted(sizes, key=lambda item: (-item[0], item[1])):
        level = "very large" if lines > VERY_LARGE_FILE else "large"
        warnings.append(f"Warning: {level} file: {name} ({lines} lines)")
    return warnings


def metric_summary(functions: Functions) -> list[str]:
    """Nearest-rank percentiles include every function, even small callbacks."""
    lines = []
    for label, prefix in (
        ("Python", "src/"),
        ("Frontend", "frontend/src/"),
        ("All", ""),
    ):
        rows = [row for name, row in functions.items() if name.startswith(prefix)]
        if not rows:
            continue
        above = sum(
            any(row[key] > limit for key, limit in LIMITS.items()) for row in rows
        )
        lines.append(
            f"{label}: functions={len(rows)}, above at least one limit={above}"
        )
        for key, limit in LIMITS.items():
            values = sorted(row[key] for row in rows)
            p90, p95, p99 = (
                values[ceil(len(rows) * p / 100) - 1] for p in (90, 95, 99)
            )
            lines.append(
                f"  {key}: p90={p90}, p95={p95}, p99={p99}, max={values[-1]}, "
                f"above {limit}={sum(value > limit for value in values)}"
            )
    return lines

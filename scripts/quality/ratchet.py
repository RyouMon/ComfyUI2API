"""Measure repository debt and reject both new violations and increased allowances."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .boundaries import violations
from .graph import Functions, Graph, cycle_edges

BASELINE = ".quality-baseline.json"
SCHEMA = 2
LIMITS = {
    "functionLines": 100,
    "cognitiveComplexity": 15,
    "cyclomaticComplexity": 15,
    "nestingDepth": 4,
}
SETS = ("legacyPaths", "forbiddenImports", "cycleEdges")


def measure(graph: Graph, functions: Functions) -> dict:
    """Only blocking rules belong in the baseline, including when it is tightened."""
    legacy, forbidden = violations(graph)
    return {
        "schema": SCHEMA,
        "limits": LIMITS.copy(),
        **{
            rule: {
                name: values[rule]
                for name, values in functions.items()
                if values[rule] > limit
            }
            for rule, limit in LIMITS.items()
        },
        "legacyPaths": legacy,
        "forbiddenImports": forbidden,
        "cycleEdges": sorted(cycle_edges(graph)),
    }


def validate(data: dict) -> None:
    if set(data) != {"schema", "limits", *LIMITS, *SETS} or data["schema"] != SCHEMA:
        raise ValueError("invalid baseline schema")
    if data["limits"] != LIMITS:
        raise ValueError(f"baseline limits must match {LIMITS}")
    for key, limit in LIMITS.items():
        if not isinstance(data[key], dict) or any(
            type(n) is not int or n <= limit for n in data[key].values()
        ):
            raise ValueError(f"invalid {key} allowance")
    for key in SETS:
        if not isinstance(data[key], list) or not all(
            isinstance(s, str) for s in data[key]
        ):
            raise ValueError(f"invalid {key} list")
        if data[key] != sorted(set(data[key])):
            raise ValueError(f"{key} must be sorted and unique")


def regressions(previous: dict, current: dict) -> list[str]:
    validate(previous)
    validate(current)
    errors = []
    for rule, limit in LIMITS.items():
        for key, count in current[rule].items():
            maximum = previous[rule].get(key, limit)
            if count > maximum:
                errors.append(f"{rule}: {key} ({count} > {maximum})")
    for rule in SETS:
        for item in sorted(set(current[rule]) - set(previous[rule])):
            errors.append(f"{rule}: {item}")
    return errors


def read_base(root: Path, ref: str) -> dict | None:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=root, encoding="utf-8")

    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    if not git("ls-tree", "--name-only", commit, "--", BASELINE).strip():
        return None  # The first PR installing the gate has no tracked baseline yet.
    return json.loads(git("show", f"{commit}:{BASELINE}"))


def check(root: Path, current: dict, *, base: str, tighten: bool) -> list[str]:
    path = root / BASELINE
    saved = json.loads(path.read_text(encoding="utf-8"))
    previous = read_base(root, base)
    if previous is not None:
        errors = regressions(previous, saved)
        if errors:
            return [f"baseline weakened against {base}: {e}" for e in errors]
    errors = regressions(saved, current)
    if errors or current == saved:
        return errors

    if not tighten:
        return [
            "Architecture improved. Run scripts/verify.py --tighten and commit the smaller baseline."
        ]
    path.write_text(
        json.dumps(current, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return []

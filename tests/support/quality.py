from __future__ import annotations

import json
import subprocess

from scripts.quality.ratchet import (
    BASELINE,
    LIMITS,
    SCHEMA,
)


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


def commit_baseline(tmp_path, data):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    if not (tmp_path / ".git").exists():
        git("init", "-q")
    write(tmp_path, BASELINE, json.dumps(data))
    git("add", BASELINE)
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "baseline",
    )

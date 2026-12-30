from __future__ import annotations

import pytest

from scripts.quality.boundaries import violations
from scripts.quality.ratchet import (
    regressions,
)
from tests.support.quality import snapshot


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("src/comfyui2api/schemas/common.py", "src/comfyui2api/core/config.py"),
        ("src/comfyui2api/mcp/server.py", "src/comfyui2api/api/public.py"),
        (
            "src/comfyui2api/workflows/bindings.py",
            "src/comfyui2api/persistence/tasks.py",
        ),
        ("src/comfyui2api/api/request.py", "sqlite3"),
        ("frontend/src/lib/helpers.ts", "frontend/src/features/chat/store.ts"),
        (
            "frontend/src/components/ui/button.tsx",
            "frontend/src/components/ModelEditor.tsx",
        ),
        ("frontend/src/components/ui/button.tsx", "frontend/src/lib/chat-store.ts"),
        (
            "frontend/src/features/chat/view.tsx",
            "frontend/src/features/models/form.tsx",
        ),
    ],
)
def test_should_reject_edges_when_modules_cross_forbidden_layers(source, target):
    graph = {source: {target}}
    if "/" in target:
        graph[target] = set()
    assert violations(graph)[1] == [f"{source} -> {target}"]


def test_should_flag_misplaced_modules_when_functions_are_within_limits():
    flat = ["frontend/src/components/New.tsx", "src/comfyui2api/new.py"]
    paths, _ = violations(
        {
            path: set()
            for path in flat
            + [
                "frontend/src/features/chat/Composer.tsx",
                "src/comfyui2api/generation/jobs.py",
            ]
        }
    )
    assert paths == flat
    assert len(regressions(snapshot(), snapshot(legacyPaths=paths))) == 2

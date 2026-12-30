"""Only the application entry point can compose unrelated layers."""

from __future__ import annotations

from .graph import Graph

BACKEND = {
    "schemas": set(),
    "preview": {"schemas", "fastapi", "starlette"},
    "core": set(),
    "api": {
        "fastapi",
        "starlette",
        "schemas",
        "core",
        "services",
        "generation",
        "workflows",
        "media",
        "integrations",
    },
    "mcp": {
        "fastapi",
        "starlette",
        "schemas",
        "core",
        "services",
        "generation",
        "workflows",
        "media",
    },
    "services": {
        "core",
        "schemas",
        "generation",
        "workflows",
        "media",
        "prompting",
        "persistence",
        "clients",
    },
    "generation": {
        "schemas",
        "core",
        "prompting",
        "media",
        "workflows",
        "persistence",
        "clients",
    },
    "workflows": {"core", "schemas"},
    "media": {"core", "clients", "httpx"},
    "prompting": {"core", "workflows", "clients", "media", "httpx"},
    "persistence": {"core", "sqlite3"},
    "clients": {"core", "workflows", "httpx"},
    "integrations": {"core", "workflows", "schemas", "services"},
}
ALLOWED = {
    **BACKEND,
    "shared": set(),
    "ui": {"shared"},
    "layout": {"shared", "ui"},
    "feature": {"shared", "ui", "layout", "business-lib"},
    "business-lib": {"shared"},
}


def backend_layer(path: str) -> tuple[str, bool]:
    prefix = "src/comfyui2api/"
    if not path.startswith(prefix):
        return "unknown", True
    name = path.removeprefix(prefix)
    if name in {"__init__.py", "__main__.py", "main.py"}:
        return "entry", False
    layer, _, child = name.partition("/")
    if child and layer in BACKEND:
        return layer, False
    return "unknown", True


def frontend_layer(path: str) -> tuple[str, bool]:
    name = path.removeprefix("frontend/src/")
    if name in {"main.tsx", "App.tsx"} or name.startswith("app/"):
        return "entry", False
    if name.startswith("lib/") and name not in {"lib/utils.ts", "lib/ids.ts"}:
        return "business-lib", False
    if name.startswith(("lib/", "hooks/")):
        return "shared", False
    if name.startswith("components/ui/"):
        return "ui", False
    if name.startswith("components/layout/"):
        return "layout", False
    if name.startswith("features/") and name.count("/") >= 2:
        return "feature/" + name.split("/")[1], False
    if name.startswith("components/"):
        return "feature/legacy", True
    return "unknown", True


def violations(graph: Graph) -> tuple[list[str], list[str]]:
    layers = {}
    misplaced = []
    for path in graph:
        layer, old = (
            frontend_layer(path)
            if path.startswith("frontend/")
            else backend_layer(path)
        )
        layers[path] = layer
        if old:
            misplaced.append(path)
    forbidden = []
    for path, targets in graph.items():
        layer = layers[path]
        if layer == "entry":
            if "sqlite3" in targets:
                forbidden.append(f"{path} -> sqlite3")
            continue
        allowed = ALLOWED.get(layer.partition("/")[0], set())
        for target in targets:
            other = layers.get(target, target)
            if other != layer and other not in allowed:
                forbidden.append(f"{path} -> {target}")
    return sorted(misplaced), sorted(forbidden)

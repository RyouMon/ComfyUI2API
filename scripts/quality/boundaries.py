"""Layer policy for new packages, with roles assigned to legacy flat modules too."""
from __future__ import annotations

from .graph import Graph

# New files belong under a package, not next to the old flat modules.
LEGACY = {
    "api": {"auth", "public_api"},
    "mcp": {"mcp_server"},
    "generation": {"tasks", "instances"},
    "workflows": {
        "workflow", "ui_workflow", "aspect_ratio", "models", "model_presets",
        "model_variants", "images", "capabilities",
    },
    "media": {"media", "thumbnails", "image_output", "video_preprocess"},
    "prompting": {"context_ir", "image_ir", "media_understanding", "guides", "official_skills", "skill_packages"},
    "persistence": {"storage", "admin_store", "chat"},
    "clients": {"comfy", "llm"},
    "integrations": {"toonflow_export"},
    "core": {"audit"},
}

# Same-layer imports are allowed. Composition happens in the entry point.
ALLOWED = {
    "contract": set(),
    "preview": {"contract", "fastapi", "starlette"},
    "core": set(),
    "api": {"fastapi", "starlette", "contract", "core", "generation", "workflows", "media", "integrations"},
    "mcp": {"fastapi", "starlette", "contract", "core", "generation", "workflows", "media"},
    "generation": {"contract", "core", "prompting", "media", "workflows", "persistence", "clients"},
    "workflows": {"core", "contract"},
    "media": {"core", "clients"},
    "prompting": {"core", "workflows", "clients", "media"},
    "persistence": {"core", "sqlite3"},
    "clients": {"core", "workflows"},
    "integrations": {"core", "workflows", "contract", "generation"},
    "shared": set(),
    "ui": {"shared"},
    "layout": {"shared", "ui"},
    "feature": {"shared", "ui", "layout", "business-lib"},
    "business-lib": {"shared"},
}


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
# Retire the previous namespace and rules together after the application cutover.
ALLOWED.update({
    "new-" + name: {"new-" + layer if layer in BACKEND else layer for layer in targets}
    for name, targets in BACKEND.items()
})


def backend_layer(path: str) -> tuple[str, bool]:
    """Return the layer and whether the source occupies a legacy/unknown location."""
    if path.startswith("src/comfyui2api/"):
        name = path.removeprefix("src/comfyui2api/")
        if name in {"__init__.py", "main.py", "__main__.py"}:
            return "entry", False
        top, _, child = name.partition("/")
        if child and top in BACKEND:
            return "new-" + top, False
        return "unknown", True
    if path.startswith("src/comfyui2api_contract/"):
        return ("preview" if path.endswith("/api.py") else "contract"), False
    if not path.startswith("src/media_gateway/"):
        return "unknown", True
    name = path.removeprefix("src/media_gateway/").removesuffix(".py")
    if name in {"__main__", "main", "__init__"}:
        return "entry", False
    if name == "config":
        return "core", False
    top, _, child = name.partition("/")
    if child and top in LEGACY:
        return top, False
    if child and top == "magi2":
        return "prompting", False
    for layer, modules in LEGACY.items():
        if name in modules:
            return layer, True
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
        layer, old = frontend_layer(path) if path.startswith("frontend/") else backend_layer(path)
        layers[path] = layer
        if old:
            misplaced.append(path)
    forbidden = []
    for path, targets in graph.items():
        layer = layers[path]
        if layer == "entry":
            continue
        allowed = ALLOWED.get(layer.partition("/")[0], set())
        for target in targets:
            other = layers.get(target, target)
            if other != layer and other not in allowed:
                forbidden.append(f"{path} -> {target}")
    return sorted(misplaced), sorted(forbidden)

"""Read packaged data from an installed wheel or a development checkout."""
from importlib.resources import files
from pathlib import Path

PACKAGE = Path(str(files("comfyui2api")))
ASSETS = PACKAGE / "assets"


def project_root() -> Path:
    parent = PACKAGE.parent
    if parent.name == "src" and (parent.parent / "pyproject.toml").is_file():
        return parent.parent
    return Path.cwd()


def default_template() -> Path:
    bundled = ASSETS / "default" / "API模板.json"
    return bundled if bundled.is_file() else project_root() / "workflow" / bundled.name

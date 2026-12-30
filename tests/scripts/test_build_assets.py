"""Install an isolated wheel outside the working tree, without editable import hooks."""

import shutil
import subprocess
import sys
import sysconfig

from tests.support.settings import ROOT


def test_should_boot_offline_outside_checkout_when_installing_wheel(tmp_path):
    project = tmp_path / "project"
    for rel in (
        "src/comfyui2api",
        "workflow",
        "docs/api-design",
        "docs/api-reference/volcengine-ark/vendor",
    ):
        shutil.copytree(
            ROOT / rel,
            project / rel,
            ignore=shutil.ignore_patterns("__pycache__", ".git"),
        )
    for rel in ("pyproject.toml", "MANIFEST.in", "scripts/build_assets.py"):
        (project / rel).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / rel, project / rel)
    wheelhouse = tmp_path / "wheels"
    target = tmp_path / "install"
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(wheelhouse)],
        cwd=project,
        check=True,
    )
    (wheel,) = wheelhouse.glob("*.whl")
    subprocess.run(
        ["uv", "pip", "install", "--no-deps", "--target", str(target), str(wheel)],
        cwd=tmp_path,
        check=True,
    )
    program = """
import sys, importlib.util
from pathlib import Path
sys.path[:0]=sys.argv[1:]
import comfyui2api
assert Path(comfyui2api.__file__).resolve().is_relative_to(Path(sys.argv[1]))
assert not any(importlib.util.find_spec(name) for name in ["media_gateway","comfyui2api_contract"])
assert "comfyui2api.main" not in sys.modules
from comfyui2api.preview.main import app as preview
from fastapi.testclient import TestClient
with TestClient(preview) as client:
    for url in ("/","/design","/assets/swagger-ui.css","/assets/swagger-ui-bundle.js"):
        assert client.get(url).status_code == 200
    assert client.get("/openapi.json").json()["x-preview-only"]
assert "comfyui2api.main" not in sys.modules
assert not Path("data").exists()
import httpx
from comfyui2api.main import create_app
from comfyui2api.core.resources import default_template, PACKAGE
from comfyui2api.workflows.builder import _sha256, EXPECTED_TEMPLATE_SHA256, EXPECTED_SOURCE_WORKFLOW_SHA256
from comfyui2api.prompting.skills.official import read_official
assert _sha256(default_template()) == EXPECTED_TEMPLATE_SHA256
assert _sha256(default_template().with_name("原始工作流.json")) == EXPECTED_SOURCE_WORKFLOW_SHA256
assert read_official("SKILL.md")
for name in ("prompts/t2v.md","prompts/i2v.md","NOTICE","LICENSE"):
    assert (PACKAGE/"prompting/magi2/upstream"/name).read_bytes()
with TestClient(create_app(comfy_transport=httpx.MockTransport(lambda req: httpx.Response(503)))) as client:
    assert client.get("/healthz").json()["status"]=="ok"
    assert client.get("/v1/models").json()["data"]
    assert "generateVideo" in client.get("/admin/export/toonflow.ts").text
    assert client.get("/readyz").status_code==503
"""
    import os

    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("AUTH_", "GATEWAY_", "COMFYUI_", "DEFAULT_", "LOCALAI_", "SPARK_")
        )
    }
    for key in ("DATABASE_PATH", "WORKFLOW_TEMPLATE_PATH", "DATA_DIR"):
        env.pop(key, None)
    env["PYTHONIOENCODING"] = "utf-8"
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-X",
            "utf8",
            "-c",
            program,
            str(target),
            sysconfig.get_path("purelib"),
        ],
        cwd=tmp_path,
        env=env,
        check=True,
    )

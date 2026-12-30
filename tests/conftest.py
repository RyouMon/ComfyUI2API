from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from comfyui2api.main import create_app
from comfyui2api.services.admin import AdminStore
from tests.support.context_ir_switch import calls_after_disable as calls_after_disable
from tests.support.fakes.comfyui import ImageBackend, MockComfyMCPBackend
from tests.support.generation import env as env
from tests.support.legacy_videos import gateway as gateway
from tests.support.settings import make_settings
from tests.support.upscaling import upscale_env as upscale_env


@pytest.fixture
def service(tmp_path):
    backend = ImageBackend()
    app = create_app(make_settings(tmp_path), httpx.MockTransport(backend))
    with TestClient(app) as client:
        # Isolated unit-test fixtures, never production registration.
        graph = {
            "1": {
                "class_type": "EmptyImage",
                "inputs": {"width": 64, "height": 64, "prompt": "", "seed": 0},
            },
            "2": {
                "class_type": "SaveImage",
                "inputs": {"images": ["1", 0], "filename_prefix": "test"},
            },
        }
        model = {
            "id": "test-image",
            "name": "Test image",
            "enabled": True,
            "context_ir_enabled": False,
            "config_json": {
                "media_type": "image",
                "generation": {
                    "modes": ["text"],
                    "resolutions": ["custom"],
                    "custom_dimensions": {"min": 16, "max": 1024, "step": 16},
                    "defaults": {
                        "mode": "text",
                        "resolution": "custom",
                        "ratio": "1:1",
                    },
                },
            },
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "api_json": graph,
                    "comfyui_url": "http://mock-comfy",
                    "output_node_id": "2",
                    "input_bindings": [
                        {"key": "seed", "node_id": "1", "field": "seed"},
                        {"key": "prompt", "node_id": "1", "field": "prompt"},
                        {"key": "width", "node_id": "1", "field": "width"},
                        {"key": "height", "node_id": "1", "field": "height"},
                    ],
                    "enabled": True,
                }
            ],
        }
        app.state.admin.upsert("video_models", model)
        yield client, backend, app


@pytest.fixture
def mcp_env(tmp_path: Path):
    backend = MockComfyMCPBackend()
    settings = replace(
        make_settings(tmp_path),
        auth_password="admin-password",
        auth_secret="mcp-test-secret",
        auth_api_key="mcp-secret-api-key",
        poll_seconds=0.5,
        event_poll_seconds=0.1,
    )
    app = create_app(settings, httpx.MockTransport(backend))
    with TestClient(app) as client:
        image_graph = {
            "1": {
                "class_type": "EmptyImage",
                "inputs": {"width": 64, "height": 64, "prompt": "", "seed": 0},
            },
            "2": {
                "class_type": "SaveImage",
                "inputs": {"images": ["1", 0], "filename_prefix": "mcp"},
            },
        }
        image_model = {
            "id": "mcp-test-image",
            "name": "MCP Test Image",
            "enabled": True,
            "context_ir_enabled": False,
            "config_json": {
                "media_type": "image",
                "generation": {
                    "modes": ["text", "reference"],
                    "max_images": 2,
                    "resolutions": ["custom"],
                    "custom_dimensions": {"min": 16, "max": 1024, "step": 16},
                    "defaults": {
                        "mode": "text",
                        "resolution": "custom",
                        "ratio": "1:1",
                    },
                },
            },
            "workflows": [
                {
                    "id": "default",
                    "name": "default",
                    "api_json": image_graph,
                    "comfyui_url": "http://mock-comfy",
                    "output_node_id": "2",
                    "input_bindings": [
                        {"key": "seed", "node_id": "1", "field": "seed"},
                        {"key": "prompt", "node_id": "1", "field": "prompt"},
                        {"key": "width", "node_id": "1", "field": "width"},
                        {"key": "height", "node_id": "1", "field": "height"},
                    ],
                    "enabled": True,
                }
            ],
        }
        app.state.admin.upsert("video_models", image_model)
        yield client, backend, app


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def admin(tmp_path):
    store = AdminStore(tmp_path / "admin.sqlite3")
    store.open()
    try:
        yield store
    finally:
        store.close()


def pytest_addoption(parser):
    parser.addoption(
        "--verify-collection",
        action="store_true",
        help="Require all declared tests to be collected",
    )


def pytest_collection_finish(session):
    if not session.config.getoption("--verify-collection"):
        return
    from scripts.quality.pytest_rules import collection_errors

    issues = collection_errors(
        session.config.rootpath, [item.nodeid for item in session.items]
    )
    if issues:
        raise pytest.UsageError("\n".join(issues))

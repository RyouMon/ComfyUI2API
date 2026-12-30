from __future__ import annotations

from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from comfyui2api.main import create_app
from tests.support.fakes.comfyui import MockComfy
from tests.support.settings import make_settings


@pytest.fixture
def gateway(tmp_path):
    settings = replace(make_settings(tmp_path), gateway_token="test-only")
    app = create_app(settings, comfy_transport=httpx.MockTransport(MockComfy()))
    with TestClient(app, headers={"Authorization": "Bearer test-only"}) as client:
        yield client, app.state.manager.store

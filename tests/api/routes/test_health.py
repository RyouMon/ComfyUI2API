from unittest.mock import AsyncMock

from comfyui2api.core.exceptions import ComfyUIError


def test_should_keep_liveness_when_backend_becomes_unavailable(service, monkeypatch):
    client, _, app = service
    assert client.get("/readyz").json()["status"] == "ready"
    offline = AsyncMock(side_effect=ComfyUIError("offline", "COMFYUI_UNAVAILABLE"))
    monkeypatch.setattr(app.state.manager.comfy, "system_stats", offline)
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 503

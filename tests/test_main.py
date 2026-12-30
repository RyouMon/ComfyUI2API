import httpx
from fastapi.testclient import TestClient

from comfyui2api.main import create_app
from tests.support.settings import make_settings


def test_should_own_resources_only_during_lifespan_when_booting_isolated_gateway(
    tmp_path,
):
    settings = make_settings(tmp_path)
    app = create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503)))
    assert not settings.db_path.exists()
    with TestClient(app) as client:
        assert settings.db_path.is_file()
        assert len(app.state.manager._workers) == settings.worker_count
        assert client.get("/healthz").is_success
    assert all(w.done() for w in app.state.manager._workers)
    assert app.state.admin._connection is None

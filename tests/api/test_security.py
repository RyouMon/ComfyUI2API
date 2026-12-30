from dataclasses import replace

from comfyui2api.api.security import AuthService
from tests.support.settings import make_settings


def test_should_keep_session_and_bearer_separate_when_credentials_are_enabled(tmp_path):
    settings = replace(
        make_settings(tmp_path),
        auth_secret="test-secret",
        auth_password="test-password",
        auth_api_key="fixture-long-lived-key",
    )
    auth = AuthService(settings)
    session = auth.issue_session()
    assert auth.session_valid(session) and not auth.bearer_valid(session)
    assert not auth.session_valid(settings.auth_api_key)
    assert auth.bearer_valid(settings.auth_api_key)

from comfyui2api.services.providers import _connection_test_provider


def test_should_reuse_saved_key_without_mutating_provider_when_testing_new_model():
    saved = {"api_key": "fixture", "model": "old", "config_json": {}}
    result = _connection_test_provider(
        {"api_key": "", "model": "new", "models": [{"model": "new"}]}, saved
    )
    assert result["api_key"] == "fixture" and result["model"] == "new"
    assert saved["model"] == "old"

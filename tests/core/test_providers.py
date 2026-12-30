from comfyui2api.core.providers import provider_ids


def test_should_keep_explicit_order_when_reading_legacy_provider_selections():
    assert provider_ids(
        {"ir_provider_ids_json": '["b","a","b"]', "ir_provider_id": "a"}
    ) == ["b", "a"]
    assert provider_ids({"ir_provider_ids": [], "ir_provider_id": "a"}) == ["a"]
    assert provider_ids({}) == []

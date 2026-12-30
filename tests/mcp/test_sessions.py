from comfyui2api.mcp.sessions import _SessionRegistry


def test_should_distinguish_explicit_deletion_when_recovering_sessions():
    registry = _SessionRegistry(max_sessions=2)
    key = registry.create("v1")
    assert registry.touch_or_adopt(key, "v2")["protocol_version"] == "v1"
    assert registry.delete(key) and registry.touch_or_adopt(key) is None
    assert registry.touch_or_adopt("restored", "v2")["protocol_version"] == "v2"

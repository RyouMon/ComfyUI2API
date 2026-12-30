import json

from comfyui2api.mcp.tools.common import _tool_error


def test_should_keep_text_and_structured_errors_equivalent_when_negotiating_versions():
    old = _tool_error("BAD", "invalid", protocol_version="2024-11-05")
    new = _tool_error("BAD", "invalid", protocol_version="2025-06-18")
    assert old["isError"] and "structuredContent" not in old
    assert json.loads(old["content"][0]["text"]) == new["structuredContent"]

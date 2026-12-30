from jsonschema import Draft202012Validator

from comfyui2api.mcp.catalog import MCP_TOOLS
from comfyui2api.mcp.protocol import _HANDLERS


def test_should_have_unique_executable_tools_when_publishing_catalog():
    names = [tool["name"] for tool in MCP_TOOLS]
    assert len(names) == len(set(names)) and set(names) == set(_HANDLERS)
    for tool in MCP_TOOLS:
        Draft202012Validator.check_schema(tool["inputSchema"])

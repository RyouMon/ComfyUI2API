from types import SimpleNamespace

import pytest

from comfyui2api.mcp.tools.discovery import _read_resource


@pytest.mark.anyio
async def test_should_report_unknown_resource_when_model_is_not_enabled(service):
    request = SimpleNamespace(app=service[2])
    with pytest.raises(ValueError):
        await _read_resource(request, "comfyui2api://models/unknown")

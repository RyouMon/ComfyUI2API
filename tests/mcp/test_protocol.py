import pytest

from comfyui2api.mcp.protocol import _dispatch_single


@pytest.mark.anyio
@pytest.mark.parametrize(
    "payload,code",
    [
        (None, -32600),
        ({"method": "x"}, -32600),
        ({"jsonrpc": "2.0", "id": 2, "method": "unknown"}, -32601),
        ({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": []}, -32602),
    ],
)
async def test_should_translate_validation_errors_when_dispatching_invalid_messages(
    payload, code
):
    response, version = await _dispatch_single(
        None, payload, protocol_version="2025-06-18"
    )
    assert version is None and response["error"]["code"] == code

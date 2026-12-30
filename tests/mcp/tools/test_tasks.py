from types import SimpleNamespace

import pytest

from comfyui2api.mcp.tools.tasks import list_tasks


@pytest.mark.anyio
@pytest.mark.parametrize(
    "args,code",
    [
        ({"limit": True}, "VALIDATION_ERROR"),
        ({"limit": 101}, "VALIDATION_ERROR"),
        ({"cursor": "!!"}, "INVALID_CURSOR"),
    ],
)
async def test_should_report_validation_failure_when_task_query_is_invalid(
    service, args, code
):
    result = await list_tasks(SimpleNamespace(app=service[2]), args, "2025-06-18", None)
    assert result["isError"] and result["structuredContent"]["error"]["code"] == code

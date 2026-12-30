from unittest.mock import AsyncMock, Mock

import pytest

from comfyui2api.generation.workflows import WorkflowBuilder


@pytest.mark.anyio
async def test_should_skip_upload_when_cancelled_before_build():
    client = AsyncMock()
    run = Mock()
    run.update.return_value = None
    builder = WorkflowBuilder(run, client)
    assert await builder.build("image", 0) is None
    assert await builder.build_chunk(2, {"input_path": "unused"}) is None
    client.upload.assert_not_awaited()

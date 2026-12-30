import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from comfyui2api.clients.llm import LLMError
from comfyui2api.prompting.repair import ensure_official_prompt


@pytest.mark.parametrize("invalid_reply", ["not JSON", "[]", '{"prompt_sections":{}}'])
def test_should_fail_once_and_record_diagnostics_when_repair_is_invalid(tmp_path, invalid_reply):
    client = SimpleNamespace(complete=AsyncMock(return_value=invalid_reply), last_response_metadata={})
    trace_path = tmp_path / "trace.json"
    with pytest.raises(LLMError) as caught:
        asyncio.run(ensure_official_prompt({}, "T2VA", [], "{}", client, {}, {}, trace_path))

    assert caught.value.code == "IR_PROMPT_FORMAT"
    client.complete.assert_awaited_once()
    repair = json.loads(trace_path.read_text(encoding="utf-8"))["format_repair"]
    assert repair["status"] == "failed"
    assert repair["missing_fields"]

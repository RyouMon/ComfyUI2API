from __future__ import annotations

import pytest


def test_should_reject_write_when_table_or_filtered_fields_are_invalid(admin):
    with pytest.raises(ValueError, match="不支持的配置类型"):
        admin.upsert("request_logs", {"status": "new"})
    with pytest.raises(ValueError, match="配置内容不能为空"):
        admin.upsert("system_prompts", {"id": "empty", "description": "ignored"})
    assert admin.get("system_prompts", "empty") is None

from datetime import datetime, timedelta

from comfyui2api.core.clock import utc_now


def test_should_include_utc_offset_when_serializing_a_timestamp():
    assert datetime.fromisoformat(utc_now()).utcoffset() == timedelta(0)

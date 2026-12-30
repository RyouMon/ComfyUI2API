import pytest

from comfyui2api.persistence.json_fields import config_object, decode_json, encode_json


@pytest.mark.parametrize("raw", ['{"invalid":NaN}', "null", "[]", "{"])
def test_should_reject_non_object_or_invalid_values_when_writing_configuration(raw):
    with pytest.raises(ValueError):
        config_object(raw, "模型")


def test_should_keep_unicode_when_reading_and_writing_json():
    value = {"内容": ["图片", True]}
    assert decode_json(encode_json(value), {}) == value
    assert decode_json("{", "fallback") == "fallback"

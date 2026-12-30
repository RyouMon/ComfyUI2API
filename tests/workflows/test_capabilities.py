from __future__ import annotations

import pytest

from comfyui2api.workflows.presets import open_h3_regenerate_2k_preset


def test_should_reject_configuration_when_chunk_limits_are_invalid(upscale_env):
    _, _, app = upscale_env
    preset = open_h3_regenerate_2k_preset()["model"]
    preset["id"] = "bad-chunk-model"
    preset["comfyui_instance_id"] = app.state.admin.list_comfyui_instances()[0]["id"]
    preset["ir_use_all"] = True
    preset["config_json"]["chunk_duration"] = 4
    preset["config_json"]["chunk_overlap"] = 2.5
    with pytest.raises(ValueError, match="chunk_overlap"):
        app.state.admin.upsert("video_models", preset)

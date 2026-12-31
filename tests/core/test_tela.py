import pytest

from comfyui2api.core.tela import validate_plan

BASE = {"kind": "tela", "backend_id": "gpu", "upstream_model": "h3.safetensors"}


def test_should_expand_defaults_when_using_named_weights():
    plan = validate_plan({**BASE, "mode_models": {"reference": "ref.gguf"}}, {})
    assert plan["sampling_profiles"] == {"tela-default": {}}
    assert plan["mode_models"]["reference"] == "ref.gguf"


def test_should_restrict_negative_guidance_to_video_when_using_tela_profiles():
    plan = {**BASE, "sampling_profiles": {"tela-default": {"cfg": 4.0, "prompt_neg": "flicker"}}}
    assert validate_plan(plan, {"media_type": "video"})["sampling_profiles"]["tela-default"]["prompt_neg"] == "flicker"
    with pytest.raises(ValueError, match="负面提示词"):
        validate_plan(plan, {"media_type": "image"})


@pytest.mark.parametrize("patch", [
    {"upstream_model": "default"}, {"upstream_model": "../file"}, {"upstream_model": "C:\\model"},
    {"mode_models": {"first": "/tmp/weights"}}, {"token": "secret"}, {"enabled": False},
    {"default_sampling_profile": "unknown"}, {"sampling_profiles": {"tela-default": {"steps": 0}}},
    {"sampling_profiles": {"tela-default": {"options": "arbitrary=true"}}},
])
def test_should_reject_unbound_or_unsafe_options_when_validating_tela_plans(patch):
    with pytest.raises(ValueError):
        validate_plan({**BASE, **patch}, {})


@pytest.mark.parametrize("config", [
    {"role": "video_upscale"}, {"auto_chunk": True},
    {"media_type": "image", "generation": {"negative_prompt": True}},
    {"media_type": "image", "generation": {"mask": True}},
])
def test_should_fail_early_when_capabilities_are_not_supported(config):
    with pytest.raises(ValueError):
        validate_plan(BASE, config)

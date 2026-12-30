from __future__ import annotations

from comfyui2api.workflows.builder import resolve_dimensions


def test_should_isolate_default_dimensions_when_enabling_2k_profile(upscale_env):
    client, _, _ = upscale_env
    assert resolve_dimensions("2K", "16:9") == ("2K", "16:9", 2560, 1440)
    assert resolve_dimensions("2K", "9:16") == ("2K", "9:16", 1440, 2560)
    assert resolve_dimensions("2K", "3:4") == ("2K", "3:4", 1664, 2208)

    # Regular H3 model must NOT expose 2K by default.
    regular = client.get("/v1/models/minimaxh3").json()
    assert "2K" not in regular["capabilities"]["resolutions"]
    assert regular["capabilities"]["max_reference_images"] == 9
    assert regular["capabilities"]["max_reference_videos"] == 3

    # Dedicated upscale model exposes 2K, auto ratio default, and single-video reference limit.
    upscale = client.get("/v1/models/minimax-h3-upscale-2k").json()
    assert "2K" in upscale["capabilities"]["resolutions"]
    assert upscale["capabilities"]["defaults"]["resolution"] == "2K"
    assert upscale["capabilities"]["defaults"]["ratio"] == "auto"
    assert upscale["capabilities"]["modes"] == ["reference"]
    assert upscale["capabilities"]["max_reference_images"] == 0
    assert upscale["capabilities"]["max_reference_videos"] == 1
    assert upscale["capabilities"]["max_reference_audios"] == 0
    assert set(upscale["parameters_schema"]["properties"]) == {
        "steps",
        "sharp_curve",
        "strength",
    }


def test_should_expose_model_and_guide_when_loading_upscale_presets(upscale_env):
    client, _, _ = upscale_env
    presets_resp = client.get("/admin/model-presets")
    assert presets_resp.status_code == 200
    presets = presets_resp.json()["data"]
    assert any(item["preset_id"] == "open-h3-regenerate-2k" for item in presets)

    bootstrap = client.get("/admin/bootstrap").json()
    assert any(
        item["preset_id"] == "open-h3-regenerate-2k"
        for item in bootstrap["modelPresets"]
    )

    guides = client.get("/admin/guide-presets").json()["data"]
    assert any(item["id"] == "open-h3-regenerate-2k" for item in guides)

from __future__ import annotations


def test_should_advertise_auto_ratio_when_listing_image_and_video_models(env):
    client, _, _, _ = env
    models = client.get("/v1/models").json()["data"]
    image_models = [m for m in models if m["type"] == "image"]
    video_models = [m for m in models if m["type"] == "video"]
    assert image_models and video_models
    for item in image_models + video_models:
        assert item["capabilities"]["ratios"][0] == "auto"

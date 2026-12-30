from tests.support.settings import make_settings


def test_should_keep_model_snapshot_when_reseeding_twice(admin, tmp_path):
    settings = make_settings(tmp_path)
    admin.seed_defaults(settings)
    ids = {m["id"] for m in admin.list_video_models()}
    assert "minimaxh3" in ids
    before = admin.get_raw("video_models", "minimaxh3")
    admin.seed_defaults(settings)
    assert admin.get_raw("video_models", "minimaxh3") == before

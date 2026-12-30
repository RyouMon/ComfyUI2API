from tests.support.settings import make_settings


def test_should_reuse_migrated_guide_when_bootstrapping_existing_catalog(
    admin, tmp_path
):
    admin.seed_defaults(make_settings(tmp_path))
    admin.migrate_guides()
    guides = admin.list_guides()
    assert guides and all(
        m["config_json"]["guide_id"] for m in admin.list_video_models()
    )
    admin.migrate_guides()
    assert admin.list_guides() == guides

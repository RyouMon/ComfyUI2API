def test_should_count_hits_and_evict_old_entries_when_cache_is_full(admin):
    info = dict(
        sha256="fixture",
        kind="image",
        provider_id="p",
        model="m",
        version="v1",
        payload={"kind": "image"},
        max_entries=1,
    )
    admin.put_media_understanding_cache("a", **info)
    assert admin.get_media_understanding_cache("a")["hit_count"] == 1
    assert admin.get_media_understanding_cache("a")["hit_count"] == 2
    admin.put_media_understanding_cache("b", **info)
    assert admin.get_media_understanding_cache("a") is None
    assert admin.get_media_understanding_cache("b")["payload"] == info["payload"]

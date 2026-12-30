import pytest

from comfyui2api.core.connection_urls import canonical_proxy_url, canonical_url


def test_should_keep_gateway_subpath_when_removing_trailing_separator():
    assert (
        canonical_url(" https://EXAMPLE.COM:443/comfy/ ")
        == "https://example.com:443/comfy"
    )
    with pytest.raises(ValueError):
        canonical_proxy_url("https://example.com/comfy")


@pytest.mark.parametrize(
    "url",
    [
        "http://user:token@example.test",
        "http://example.test?foo=bar",
        "http://localhost:99999",
        "file:///tmp",
    ],
)
def test_should_reject_invalid_addresses_when_validating_both_endpoints(url):
    for validator in [canonical_url, canonical_proxy_url]:
        with pytest.raises(ValueError):
            validator(url)

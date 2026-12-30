from __future__ import annotations

TABLE = "llm_providers"

URL = "/admin/llm-providers"


def provider():
    return {
        "id": "studio",
        "name": "Studio",
        "base_url": "https://llm.invalid/v1",
        "api_key": "fixture-key",
        "config_json": {
            "proxy_url": "http://proxy.invalid",
            "tls_verify": False,
            "extra": {"option": "custom"},
            "models": [{"model": "text", "max_tokens": 512}, "vision"],
        },
    }

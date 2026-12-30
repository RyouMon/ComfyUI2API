def test_should_omit_provider_secrets_when_bootstrapping_admin(service):
    client, _, app = service
    app.state.admin.upsert(
        "llm_providers",
        {
            "name": "one",
            "base_url": "http://mock/v1",
            "model": "text",
            "api_key": "fixture-secret",
        },
        "private",
    )
    response = client.get("/admin/bootstrap")
    assert response.is_success and "fixture-secret" not in response.text
    provider = next(
        item for item in response.json()["llmProviders"] if item["id"] == "private"
    )
    assert provider["api_key_configured"] and "api_key" not in provider

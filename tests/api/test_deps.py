from tests.support.factories import body


def test_should_keep_tombstones_private_when_replaying_deleted_task(service):
    from tests.support.assertions import wait

    client, backend, _ = service
    headers = {"Idempotency-Key": "deleted"}
    response = client.post("/v1/images/generations", json=body(), headers=headers)
    key = response.json()["id"]
    assert response.headers["location"] == f"/v1/tasks/{key}"
    wait(client, key)
    client.delete(f"/v1/tasks/{key}").raise_for_status()
    assert client.get(f"/v1/tasks/{key}").status_code == 404
    assert (
        client.post("/v1/images/generations", json=body(), headers=headers).status_code
        == 410
    )
    assert len(backend.jobs) == 1

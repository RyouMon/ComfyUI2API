import pytest


@pytest.mark.parametrize(
    "artifact",
    [
        "detail",
        "understanding",
        "files/missing.json",
        "understanding/artifacts/missing.jpg",
    ],
)
def test_should_hide_task_artifacts_when_task_is_unknown(service, artifact):
    client, _, _ = service
    assert client.get(f"/admin/tasks/unknown/{artifact}").status_code == 404

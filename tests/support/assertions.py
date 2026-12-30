import time

from fastapi.testclient import TestClient


def wait(client, tid):
    for _ in range(100):
        result = client.get("/v1/tasks/" + tid)
        assert result.status_code == 200, result.text
        task = result.json()
        if task["status"] in ("completed", "failed", "cancelled"):
            return task
        time.sleep(0.03)
    raise AssertionError(task)


def wait_task(client: TestClient, task_id: str) -> dict:
    last = None
    for _ in range(150):
        resp = client.get(f"/v1/tasks/{task_id}")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in ("completed", "failed", "cancelled"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"Task did not finish in time: {last}")

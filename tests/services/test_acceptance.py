from __future__ import annotations

import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import httpx

from comfyui2api.main import create_app
from tests.support.fakes.comfyui import MockComfy
from tests.support.settings import make_settings


class ChatSubmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_should_cancel_only_requested_job_when_retrying_a_durable_submission(
        self,
    ):
        with tempfile.TemporaryDirectory() as raw:
            settings = replace(make_settings(Path(raw)), worker_count=0)
            mock = MockComfy()
            body = {
                "model": "minimaxh3",
                "content": [{"type": "text", "text": "a cat by the window"}],
                "duration": 1,
            }
            headers = {"Idempotency-Key": "thread-A:reply-A"}
            app = create_app(settings, comfy_transport=httpx.MockTransport(mock))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://gateway"
                ) as client:
                    first, duplicate = await asyncio.gather(
                        *[
                            client.post(
                                "/v1/videos/generations", json=body, headers=headers
                            )
                            for _ in range(2)
                        ]
                    )
                    self.assertEqual(first.status_code, 202, first.text)
                    self.assertEqual(duplicate.status_code, 200, duplicate.text)
                    task_id = first.json()["id"]
                    self.assertEqual(task_id, duplicate.json()["id"])
                    conflict = await client.post(
                        "/v1/videos/generations",
                        json={**body, "duration": 2},
                        headers=headers,
                    )
                    self.assertEqual(conflict.status_code, 409)
                    other = await client.post(
                        "/v1/videos/generations",
                        json=body,
                        headers={"Idempotency-Key": "thread-B:reply-B"},
                    )
                    self.assertNotEqual(task_id, other.json()["id"])
                    await client.post(f"/v1/tasks/{task_id}/cancel")
                    duplicate_cancelled = await client.post(
                        "/v1/videos/generations", json=body, headers=headers
                    )
                    self.assertEqual(duplicate_cancelled.json()["id"], task_id)
                    self.assertEqual(duplicate_cancelled.json()["status"], "cancelled")
                    self.assertNotEqual(
                        (await client.get(f"/v1/tasks/{other.json()['id']}")).json()[
                            "status"
                        ],
                        "cancelled",
                    )
                    self.assertEqual(
                        app.state.manager.store.connection.execute(
                            "SELECT count(*) FROM tasks"
                        ).fetchone()[0],
                        2,
                    )
            restarted = create_app(
                settings, comfy_transport=httpx.MockTransport(MockComfy())
            )
            async with restarted.router.lifespan_context(restarted):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=restarted),
                    base_url="http://gateway",
                ) as client:
                    recovered = await client.post(
                        "/v1/videos/generations", json=body, headers=headers
                    )
                    self.assertEqual(recovered.json()["id"], task_id)
                    self.assertEqual(recovered.json()["status"], "cancelled")
                    self.assertEqual(
                        restarted.state.manager.store.connection.execute(
                            "SELECT count(*) FROM tasks"
                        ).fetchone()[0],
                        2,
                    )


def test_should_accept_once_when_event_write_failed_before_replay(service):
    from contextlib import closing

    from fastapi.testclient import TestClient

    from tests.support.assertions import wait
    from tests.support.factories import body

    _, backend, app = service
    store = app.state.manager.store
    store.connection.execute("""CREATE TRIGGER stop_event BEFORE INSERT ON task_events
            BEGIN SELECT RAISE(ABORT, 'event failed'); END""")
    with closing(TestClient(app, raise_server_exceptions=False)) as client:

        def submit():
            return client.post(
                "/v1/images/generations",
                json=body(),
                headers={"Idempotency-Key": "retry-event"},
            )

        assert submit().status_code == 500
        assert store.queued_ids() == [] and not store.connection.in_transaction
        store.connection.execute("DROP TRIGGER stop_event")
    client = service[0]
    first = submit()
    assert first.status_code == 202
    assert wait(client, first.json()["id"])["status"] == "completed"
    assert submit().headers["Idempotency-Replayed"] == "true"
    assert len(backend.jobs) == 1

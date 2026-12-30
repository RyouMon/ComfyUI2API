from __future__ import annotations

import io

from PIL import Image

from tests.support.assertions import wait
from tests.support.factories import body


def test_should_preserve_typed_outputs_when_rendering_admin_image_results(service):
    client, _, _ = service
    accepted = client.post(
        "/v1/images/generations",
        json=body(n=2),
        headers={"Idempotency-Key": "audit-images"},
    )
    assert accepted.status_code == 202, accepted.text
    tid = accepted.json()["id"]
    task = wait(client, tid)
    assert task["status"] == "completed", task
    detail = client.get(f"/admin/tasks/{tid}/detail").json()
    assert "video_url" not in detail["task"]
    expected = [
        {k: v for k, v in output.items() if v is not None} for output in task["outputs"]
    ]
    assert detail["task"]["outputs"] == expected
    assert len(detail["task"]["outputs"]) == 2
    assert (
        client.get("/admin/requests/" + detail["id"]).json()["task"]["outputs"]
        == expected
    )
    for output in detail["task"]["outputs"]:
        assert output["type"] == "image"
        assert "path" not in output
        response = client.get(output["url"], params={"download": "true"})
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert "attachment;" in response.headers["content-disposition"]
        assert Image.open(io.BytesIO(response.content)).size == (64, 64)


def test_should_use_task_output_url_when_enriching_legacy_video(tmp_path):
    from comfyui2api.core.audit import enrich_detail

    detail = enrich_detail(
        {
            "task_id": "vid_old",
            "task": {
                "status": "completed",
                "video_path": "/data/tasks/vid_old/video.mp4",
                "output": {"filename": "video.mp4"},
            },
        },
        tmp_path,
    )
    output = detail["task"]["outputs"][0]
    assert output["type"] == "video"
    assert output["mime_type"] == "video/mp4"
    assert output["url"] == "/v1/tasks/vid_old/outputs/output-1"
    assert not enrich_detail(
        {"task_id": "tsk_empty", "task": {"status": "failed"}}, tmp_path
    )["task"]["outputs"]

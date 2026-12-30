from __future__ import annotations

import json

from starlette.requests import Request

from comfyui2api.schemas.images import ImageGenerationRequest
from comfyui2api.services.task_queries import _detail_original_request


def test_should_resolve_input_urls_when_details_contain_stored_files():
    request = Request(
        {
            "type": "http",
            "scheme": "http",
            "server": ("gateway", 18888),
            "path": "/v1/tasks/tsk_detail/details",
            "headers": [],
            "query_string": b"",
            "client": ("client", 1),
            "root_path": "",
        }
    )
    ref = {
        "type": "file",
        "path": "inputs/image-01.png",
        "mime_type": "image/png",
        "name": "ref.png",
    }
    row = {
        "id": "tsk_detail",
        "request": {
            "images": [ref],
            "videos": [],
            "audios": [],
            "original_request": {
                "model": "image-model",
                "prompt": "p",
                "images": [ref],
            },
        },
    }

    original = _detail_original_request(str(request.base_url), row)
    parsed = ImageGenerationRequest.model_validate(original)
    assert parsed.images[0].url.startswith(
        "http://gateway:18888/v1/tasks/tsk_detail/inputs/image-1"
    )


from tests.support.assertions import wait
from tests.support.factories import body


def test_should_recover_visual_observations_when_ir_fails(service):
    client, backend, app = service
    tid = client.post(
        "/v1/images/generations",
        json=body(),
        headers={"Idempotency-Key": "observations"},
    ).json()["id"]
    wait(client, tid)
    folder = app.state.settings.task_dir(tid) / "understanding"
    folder.mkdir(exist_ok=True)
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "status": "complete",
                "assets": [
                    {
                        "id": "image-1",
                        "status": "complete",
                        "visual": {"description": "orange fox", "uncertainties": []},
                    },
                    {
                        "id": "video-1",
                        "status": "complete",
                        "visual_pages": [
                            {"description": "static camera", "uncertainties": []}
                        ],
                        "sampling": {"sampled_not_every_frame": True},
                    },
                    {
                        "id": "audio-1",
                        "status": "skipped",
                        "audio": {
                            "status": "skipped",
                            "limitations": "audio understanding disabled",
                        },
                    },
                ],
            }
        ),
        encoding="utf8",
    )
    detail = client.get("/v1/tasks/" + tid + "/details").json()
    observations = detail["context_ir"]["media_observations"]
    assert len(observations) == 3
    assert observations[0]["summary"] == "orange fox"
    assert (
        observations[1]["summary"] == "static camera" and observations[1]["limitations"]
    )
    assert observations[2]["status"] == "skipped" and observations[2]["limitations"]

from __future__ import annotations

import base64
import json

from media_gateway.admin_store import AdminStore
from media_gateway.media import externalize_inline_media, task_input_path
from media_gateway.public_api import _detail_original_request
from comfyui2api_contract.models import ImageGenerationRequest
from starlette.requests import Request
from test_gateway import PNG_BYTES, make_settings


def test_inline_media_is_written_before_task_json(tmp_path):
    settings = make_settings(tmp_path)
    data_url = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
    request = {
        "model": "image-model",
        "images": [{"type": "base64", "data": data_url, "name": "参考图.png"}],
        "original_request": {"content": [{"type": "image_url", "image_url": {"url": data_url}}]},
    }

    transformed = externalize_inline_media(request, settings, "tsk_media")
    serialized = json.dumps(transformed, ensure_ascii=False)

    assert "base64" not in serialized
    assert transformed["images"][0]["path"] == "inputs/image-01.png"
    assert transformed["original_request"]["content"][0]["image_url"]["path"] == "inputs/image-01.png"
    path = task_input_path(settings.task_dir("tsk_media"), transformed["images"][0])
    assert path.read_bytes() == PNG_BYTES


def test_request_logs_keep_only_newest_entries(tmp_path):
    store = AdminStore(tmp_path / "admin.sqlite3", request_log_max_entries=2)
    store.open()
    try:
        ids = [store.create_request_log(model_id="m", mode="direct", input_data={"n": i}, normalized={}) for i in range(3)]
        assert store.counts()["requests"] == 2
        present = {row[0] for row in store.connection.execute("SELECT id FROM request_logs")}
        assert ids[0] not in present
        assert {ids[1], ids[2]} == present
    finally:
        store.close()


def test_details_turn_file_refs_back_into_api_urls():
    request = Request({
        "type": "http",
        "scheme": "http",
        "server": ("gateway", 18888),
        "path": "/v1/tasks/tsk_detail/details",
        "headers": [],
        "query_string": b"",
        "client": ("client", 1),
        "root_path": "",
    })
    ref = {"type": "file", "path": "inputs/image-01.png", "mime_type": "image/png", "name": "ref.png"}
    row = {"id": "tsk_detail", "request": {"images": [ref], "videos": [], "audios": [], "original_request": {"model": "image-model", "prompt": "p", "images": [ref]}}}

    original = _detail_original_request(request, row)
    parsed = ImageGenerationRequest.model_validate(original)
    assert parsed.images[0].url.startswith("http://gateway:18888/v1/tasks/tsk_detail/inputs/image-1")

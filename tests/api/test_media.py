import base64
import io
import shutil
import subprocess

import pytest
from PIL import Image

from tests.support.assertions import wait
from tests.support.factories import body


def test_should_revalidate_previews_separately_when_requesting_original_bytes(service):
    client, _, app = service
    task_id = client.post(
        "/v1/images/generations", json=body(), headers={"Idempotency-Key": "chat-preview"}
    ).json()["id"]
    url = wait(client, task_id)["outputs"][0]["url"]
    original = client.get(url)
    preview = client.get(url, params={"preview": "result"})
    assert preview.headers["content-type"] == "image/webp"
    assert preview.headers["cache-control"] == "private, max-age=300"
    assert preview.headers["vary"] == "Cookie, Authorization"
    with Image.open(io.BytesIO(preview.content)) as image:
        assert image.size == (64, 64)
    assert client.get(url + "?preview=result&download=true").content == original.content
    assert original.headers["etag"] != preview.headers["etag"]
    for query, response in (("", original), ("?preview=result", preview)):
        headers = {"If-None-Match": '"older", W/' + response.headers["etag"]}
        repeat = client.get(url + query, headers=headers)
        assert repeat.status_code == 304 and not repeat.content
        assert repeat.headers["etag"] == response.headers["etag"]
    path = app.state.settings.task_dir(task_id) / "outputs/output-1.png"
    Image.new("RGB", (900, 1200), "blue").save(path)
    preview_headers = {"If-None-Match": preview.headers["etag"]}
    changed = client.get(url + "?preview=result", headers=preview_headers)
    assert changed.status_code == 200 and changed.headers["etag"] != preview.headers["etag"]
    with Image.open(io.BytesIO(changed.content)) as image:
        assert image.size == (768, 1024)
    assert client.delete(f"/v1/tasks/{task_id}").status_code == 204
    assert client.get(url + "?preview=result", headers=preview_headers).status_code == 404


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires FFmpeg to generate a test video")
def test_should_keep_full_frame_when_previewing_a_chat_video(service, tmp_path):
    client, _, _ = service
    path = tmp_path / "wide.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=640x360",
            "-frames:v",
            "2",
            "-c:v",
            "mpeg4",
            str(path),
        ],
        check=True,
    )
    data = "data:video/mp4;base64," + base64.b64encode(path.read_bytes()).decode()
    pair = {
        "user": {"role": "user", "id": "user", "content": [{"type": "file", "data": data}]},
        "assistant": {"role": "assistant", "id": "reply"},
    }
    assert client.post("/admin/chat/sessions/video/messages/pair", json=pair).is_success
    rows = client.get("/admin/chat/state").json()["messages"]
    url = next(row for row in rows if row["role"] == "user")["content"][0]["data"]
    response = client.get(url + "?preview=attachment")
    assert response.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(response.content)) as frame:
        assert frame.size == (384, 216)
    partial = client.get(url, headers={"Range": "bytes=0-19"})
    assert partial.status_code == 206 and partial.content == path.read_bytes()[:20]

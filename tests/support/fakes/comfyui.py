import io
import json
from pathlib import Path

import httpx
from PIL import Image, PngImagePlugin


class MockComfy:
    def __init__(self) -> None:
        self.prompt_id = ""
        self.history_calls = 0
        self.uploads: list[dict] = []
        self.prompt_submissions = 0
        self.cancel_calls: list[str] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/upload/image":
            self.uploads.append({"body": request.content})
            return httpx.Response(
                200,
                json={
                    "name": f"upload-{len(self.uploads)}.bin",
                    "subfolder": "mock-input",
                    "type": "input",
                },
                request=request,
            )
        if request.method == "POST" and path == "/prompt":
            self.prompt_submissions += 1
            payload = json.loads(request.content.decode("utf-8"))
            self.prompt_id = str(payload["prompt_id"])
            graph = payload["prompt"]
            assert graph["3"]["inputs"]["mode"] == "reference"
            assert graph["7"]["class_type"] == "SaveVideo"
            return httpx.Response(
                200,
                json={"prompt_id": self.prompt_id, "node_errors": {}},
                request=request,
            )
        if (
            request.method == "POST"
            and path.startswith("/api/jobs/")
            and path.endswith("/cancel")
        ):
            parts = path.strip("/").split("/")
            assert (
                len(parts) == 4
                and parts[0:2] == ["api", "jobs"]
                and parts[3] == "cancel"
            )
            self.cancel_calls.append(parts[2])
            return httpx.Response(200, json={"cancelled": True}, request=request)
        if request.method == "GET" and path.startswith("/history/"):
            self.history_calls += 1
            if self.history_calls == 1:
                return httpx.Response(200, json={}, request=request)
            return httpx.Response(
                200,
                json={
                    self.prompt_id: {
                        "status": {"status_str": "success", "completed": True},
                        "outputs": {
                            "7": {
                                "videos": [
                                    {
                                        "filename": "result.mp4",
                                        "subfolder": "mock-output",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                    }
                },
                request=request,
            )
        if request.method == "GET" and path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        if request.method == "GET" and path == "/view":
            return httpx.Response(
                200,
                content=b"MOCK-MP4",
                headers={"content-type": "video/mp4"},
                request=request,
            )
        if request.method == "GET" and path == "/system_stats":
            return httpx.Response(
                200, json={"system": {"comfyui_version": "mock"}}, request=request
            )
        return httpx.Response(404, json={"error": "not found"}, request=request)


class ImageBackend:
    def __init__(self):
        self.jobs = {}
        self.png_outputs = {}
        self.cancelled = []
        self.block = False

    async def __call__(self, request):
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {}, "devices": []})
        if path == "/prompt":
            data = json.loads(request.content)
            self.jobs[data["prompt_id"]] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": data["prompt_id"]})
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            if self.block or pid in self.cancelled:
                return httpx.Response(200, json={})
            return httpx.Response(
                200,
                json={
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {
                            "2": {
                                "images": [
                                    {
                                        "filename": pid + ".png",
                                        "subfolder": "",
                                        "type": "output",
                                    }
                                ]
                            },
                            "preview": {"images": [{"filename": "unrelated.png"}]},
                        },
                    }
                },
            )
        if path == "/view":
            pid = Path(request.url.params["filename"]).stem
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("prompt", json.dumps(self.jobs[pid]))
            out = io.BytesIO()
            Image.new("RGB", (64, 64), "teal").save(out, format="PNG", pnginfo=metadata)
            self.png_outputs[pid] = out.getvalue()
            return httpx.Response(
                200,
                content=self.png_outputs[pid],
                headers={"content-type": "image/png"},
            )
        if path.startswith("/api/jobs/"):
            self.cancelled.append(path.split("/")[3])
            return httpx.Response(200, json={"cancelled": True})
        if path == "/queue":
            return httpx.Response(
                200,
                json={
                    "queue_running": [
                        [1, k, {}] for k in self.jobs if k not in self.cancelled
                    ],
                    "queue_pending": [],
                },
            )
        if path == "/upload/image":
            return httpx.Response(
                200, json={"name": "ref.png", "subfolder": "test", "type": "input"}
            )
        return httpx.Response(404)


class MockComfyMCPBackend:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self.uploads: list[str] = []
        self.block_history = False
        self.fail_next_submit = False

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(
                200,
                json={
                    "system": {"comfyui_version": "0.3.10"},
                    "devices": [{"name": "RTX", "vram_total": 24000}],
                },
                request=request,
            )
        if path == "/upload/image":
            self.uploads.append(f"upload-{len(self.uploads) + 1}.png")
            return httpx.Response(
                200,
                json={
                    "name": self.uploads[-1],
                    "subfolder": "mcp-test",
                    "type": "input",
                },
                request=request,
            )
        if path == "/prompt":
            if self.fail_next_submit:
                self.fail_next_submit = False
                return httpx.Response(
                    500, json={"error": "simulated backend failure"}, request=request
                )
            data = json.loads(request.content)
            pid = data["prompt_id"]
            self.jobs[pid] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": pid}, request=request)
        if path == "/queue":
            running = (
                [[1, k, {}] for k in self.jobs if k not in self.cancelled]
                if self.block_history
                else []
            )
            return httpx.Response(
                200,
                json={"queue_running": running, "queue_pending": []},
                request=request,
            )
        if path.startswith("/api/jobs/"):
            self.cancelled.append(path.split("/")[3])
            return httpx.Response(200, json={"cancelled": True}, request=request)
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            if self.block_history or pid in self.cancelled or pid not in self.jobs:
                return httpx.Response(200, json={}, request=request)
            graph = self.jobs[pid]
            if "2" in graph and graph["2"].get("class_type") == "SaveImage":
                outputs = {
                    "2": {
                        "images": [
                            {
                                "filename": f"{pid}.png",
                                "subfolder": "",
                                "type": "output",
                            }
                        ]
                    }
                }
            else:
                outputs = {
                    "7": {
                        "videos": [
                            {
                                "filename": f"{pid}.mp4",
                                "subfolder": "",
                                "type": "output",
                            }
                        ]
                    }
                }
            return httpx.Response(
                200,
                json={
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": outputs,
                    }
                },
                request=request,
            )
        if path == "/view":
            filename = request.url.params.get("filename", "")
            if filename.endswith(".png"):
                pid = Path(filename).stem
                metadata = PngImagePlugin.PngInfo()
                metadata.add_text("prompt", json.dumps(self.jobs.get(pid, {})))
                buf = io.BytesIO()
                Image.new("RGB", (64, 64), "royalblue").save(
                    buf, format="PNG", pnginfo=metadata
                )
                return httpx.Response(
                    200,
                    content=buf.getvalue(),
                    headers={"content-type": "image/png"},
                    request=request,
                )
            return httpx.Response(
                200,
                content=b"\x00\x00\x00\x18ftypmp42fake-video-output",
                headers={"content-type": "video/mp4"},
                request=request,
            )
        if path.startswith("/object_info/"):
            return httpx.Response(200, json={}, request=request)
        return httpx.Response(404, request=request)


class DynamicComfyBackend:
    def __init__(self) -> None:
        self.offline = False
        self.fail_on_submit_call: int | None = None
        self.fail_on_upload_call: int | None = None
        self.fail_job_once = False
        self.submit_calls = 0
        self.upload_calls = 0
        self.jobs: dict[str, dict] = {}
        self.completed_jobs: dict[str, dict] = {}
        self.in_queue: set[str] = set()
        self.requested_urls: list[str] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requested_urls.append(str(request.url))
        if self.offline:
            raise httpx.ConnectError("ComfyUI offline", request=request)
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(
                200, json={"system": {}, "devices": []}, request=request
            )
        if path == "/upload/image":
            self.upload_calls += 1
            if self.fail_on_upload_call == self.upload_calls:
                raise httpx.ConnectError(
                    "ComfyUI disconnected during upload", request=request
                )
            return httpx.Response(
                200,
                json={
                    "name": f"ref-{self.upload_calls}.png",
                    "subfolder": "test",
                    "type": "input",
                },
                request=request,
            )
        if path == "/prompt":
            self.submit_calls += 1
            if self.fail_on_submit_call == self.submit_calls:
                raise httpx.ConnectError(
                    "ComfyUI disconnected during submit", request=request
                )
            data = json.loads(request.content)
            pid = data["prompt_id"]
            self.jobs[pid] = data["prompt"]
            self.completed_jobs[pid] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": pid}, request=request)
        if path == "/queue":
            return httpx.Response(
                200,
                json={
                    "queue_running": [[1, pid, {}] for pid in self.in_queue],
                    "queue_pending": [],
                },
                request=request,
            )
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            if pid not in self.completed_jobs:
                return httpx.Response(200, json={}, request=request)
            if self.fail_job_once:
                self.fail_job_once = False
                return httpx.Response(
                    200,
                    json={
                        pid: {
                            "status": {
                                "completed": True,
                                "status_str": "error",
                                "messages": ["OOM"],
                            }
                        }
                    },
                    request=request,
                )
            graph = self.completed_jobs[pid]
            if "7" in graph and graph["7"].get("class_type") == "SaveVideo":
                return httpx.Response(
                    200,
                    json={
                        pid: {
                            "status": {"completed": True, "status_str": "success"},
                            "outputs": {
                                "7": {
                                    "videos": [
                                        {
                                            "filename": f"{pid}.mp4",
                                            "subfolder": "",
                                            "type": "output",
                                        }
                                    ]
                                }
                            },
                        }
                    },
                    request=request,
                )
            return httpx.Response(
                200,
                json={
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {
                            "2": {
                                "images": [
                                    {
                                        "filename": f"{pid}.png",
                                        "subfolder": "",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                    }
                },
                request=request,
            )
        if path == "/view":
            filename = request.url.params["filename"]
            pid = Path(filename).stem
            if filename.endswith(".mp4"):
                return httpx.Response(
                    200,
                    content=b"fake-mp4-video",
                    headers={"content-type": "video/mp4"},
                    request=request,
                )
            graph = self.completed_jobs[pid]
            width = int(graph["1"]["inputs"]["width"])
            height = int(graph["1"]["inputs"]["height"])
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("prompt", json.dumps(graph))
            out = io.BytesIO()
            Image.new("RGB", (width, height), "teal").save(
                out, format="PNG", pnginfo=metadata
            )
            return httpx.Response(
                200,
                content=out.getvalue(),
                headers={"content-type": "image/png"},
                request=request,
            )
        if path.startswith("/object_info/"):
            return httpx.Response(200, json={}, request=request)
        return httpx.Response(404, request=request)

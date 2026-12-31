"""Tela HTTP transport. Only administrators choose the origin and authentication."""
from __future__ import annotations

import asyncio
import base64
import re
from contextlib import ExitStack
from pathlib import Path

import httpx

from comfyui2api.core.exceptions import TelaError
from comfyui2api.core.paths import task_input_path

UNKNOWN = "UPSTREAM_SUBMISSION_UNKNOWN"
_UNKNOWN_MESSAGE = "无法核实 Tela 是否已接收请求。请先核查上游任务，如需重新生成请创建新任务。"


def job_error(job):
    # Avoid echoing untrusted upstream diagnostics (paths, prompts or credentials).
    message = str(job.get("error") or "").lower()
    if "host ram" in message and ("headroom" in message or "out of memory" in message):
        return TelaError("Tela 系统内存不足，请释放内存或缩短视频后重试", "TELA_HOST_MEMORY")
    if "out of memory" in message or "cuda_error_out_of_memory" in message:
        return TelaError("Tela 显存不足，请释放占用或降低分辨率后重试", "TELA_OUT_OF_MEMORY")
    return TelaError("Tela 生成失败，请检查权重、素材和采样方案", "TELA_JOB_FAILED")


def _response_error(status: int, submitting: bool = False):
    if status in (401, 403):
        return TelaError("Tela 鉴权失败，请检查 API Key", "TELA_AUTH")
    if status == 413:
        return TelaError("素材超出 Tela 请求大小限制", "TELA_TOO_LARGE")
    if submitting and (status >= 500 or status in (408, 499)):
        return TelaError(_UNKNOWN_MESSAGE, UNKNOWN)
    if status == 404:
        return TelaError("未找到 Tela 模型、任务或产物，请检查实例与保留时间", "TELA_NOT_FOUND")
    return TelaError(f"Tela 返回 HTTP {status}，请检查模型与参数", "TELA_REJECTED")


def _uploads(request):
    if request["media_type"] == "image":
        return [("image", ref) for ref in request["images"]]
    frames = [(key, request[key]) for key in ("first_frame", "last_frame") if request.get(key)]
    if frames:
        return frames
    return [(item["type"], request[item["type"] + "s"][item["index"] - 1])
            for item in request.get("referenceOrder", [])]


def _body(request, index):
    if request.get("tela_standalone"):
        return {"upscaler": request["tela_options"]["upscaler"]}
    seed = (request["seed"] + index) % (2**53)
    body = dict(model=request["upstream_model"], prompt=request["prompt"], seed=seed,
                size=f"{request['width']}x{request['height']}", **request["tela_options"])
    if request["media_type"] == "image":
        body.update(n=1, response_format="b64_json", output_format=request["output_format"])
    else:
        body["seconds"] = request["seconds"]
    return body


def _card(card):
    caps = card.get("capabilities") or {}
    return {
        "id": card["id"], "family": card.get("family"), "format": card.get("format"),
        "capabilities": {k: bool(caps.get(k)) for k in ("image", "video", "audio")},
    }


def _device(stats):
    return {
        "name": stats.get("gpu"), "type": "cuda",
        "vram_total": int(stats.get("vram_total_mb") or 0) * 1048576,
        "vram_free": int(stats.get("vram_free_mb") or 0) * 1048576,
    }


class TelaClient:
    def __init__(self, backend, transport=None, *, timeout=30):
        token = backend.get("comfyui_token")
        headers = {}
        if token and backend["auth_mode"] != "none":
            headers["Authorization"] = "Bearer " + token
        self.http = httpx.AsyncClient(
            base_url=backend["base_url"].rstrip("/") + "/", headers=headers,
            transport=transport, proxy=backend.get("proxy_url") or None,
            verify=backend.get("tls_verify", True), follow_redirects=False, trust_env=False,
            timeout=httpx.Timeout(timeout, connect=8),
        )

    async def __aenter__(self):
        await self.http.__aenter__()
        return self

    async def __aexit__(self, *args):
        await self.http.__aexit__(*args)

    async def _json(self, path, method="GET", **kwargs):
        submitting = method == "POST"
        try:
            response = await self.http.request(method, path, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise TelaError("无法连接 Tela，请检查地址与网络", "TELA_UNAVAILABLE") from exc
        except httpx.HTTPError as exc:
            if submitting:
                raise TelaError(_UNKNOWN_MESSAGE, UNKNOWN) from exc
            raise TelaError("Tela 连接中断", "TELA_UNAVAILABLE") from exc
        if not response.is_success:
            raise _response_error(response.status_code, submitting)
        try:
            obj = response.json()
            if not isinstance(obj, dict):
                raise ValueError
        except ValueError as exc:
            if submitting:
                raise TelaError(_UNKNOWN_MESSAGE, UNKNOWN) from exc
            raise TelaError("Tela 返回了无效的 JSON", "TELA_PROTOCOL") from exc
        return obj

    async def health(self):
        stats = await self._json("health")
        ready = await self._json("readyz")
        models = await self._json("v1/models")
        if not ready.get("ready") or not isinstance(models.get("data"), list):
            raise TelaError("Tela 尚未就绪或模型目录不可用", "TELA_NOT_READY")
        entries = [c for c in models["data"] if isinstance(c, dict) and c.get("id")]
        cards = [_card(c) for c in entries if not c.get("upscaler")]
        upscalers = [_card(c) for c in entries if c.get("upscaler")]
        return dict(
            ok=True, kind="tela", version=stats.get("version"), message="连接正常",
            queue={"running": stats.get("jobs_in_progress", 0), "pending": stats.get("jobs_queued", 0)},
            devices=[_device(stats)], models=cards, upscalers=upscalers,
        )

    async def _render(self, path, request, folder, index, trace, timeout):
        data = _body(request, index)
        uploads = _uploads(request)
        common = {"headers": {"X-Request-Id": trace}, "timeout": httpx.Timeout(timeout, connect=8)}
        if not uploads:
            return await self._json(path, "POST", json=data, **common)
        if "audio" in data:
            data["options"] = "audio=" + data.pop("audio")
        with ExitStack() as stack:
            files = []
            for field, ref in uploads:
                source = task_input_path(folder, ref)
                stream = stack.enter_context(source.open("rb"))
                files.append((field, (source.name, stream, ref["mime_type"])))
            return await self._json(path, "POST", data=data, files=files, **common)

    async def submit(self, request, folder, trace):
        job = await self._render("v1/videos", request, folder, 0, trace, 60)
        key = job.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,180}", key):
            raise TelaError(_UNKNOWN_MESSAGE, UNKNOWN)
        return key

    async def image(self, request, folder, index, trace, timeout):
        path = "v1/images/edits" if request["images"] else "v1/images/generations"
        result = await self._render(path, request, folder, index, trace, timeout)
        try:
            item, = result["data"]
            return await asyncio.to_thread(base64.b64decode, item["b64_json"], validate=True)
        except (ValueError, TypeError, KeyError) as exc:
            raise TelaError("Tela 未返回有效的单张图片", "TELA_NO_OUTPUT") from exc

    async def status(self, key):
        job = await self._json(f"v1/videos/{key}")
        if job.get("id") != key or job.get("status") not in {"queued", "in_progress", "completed", "failed", "cancelled"}:
            raise TelaError("Tela 任务回执无效", "TELA_PROTOCOL")
        return job

    async def delete(self, key):
        result = await self._json(f"v1/videos/{key}", "DELETE")
        if result.get("id") != key or result.get("deleted") is not True:
            raise TelaError("Tela 未确认删除目标任务", "CANCEL_UNCONFIRMED")

    async def download(self, key: str, target: Path):
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".part")
        try:
            async with self.http.stream("GET", f"v1/videos/{key}/content") as response:
                if not response.is_success:
                    raise _response_error(response.status_code)
                with temp.open("wb") as stream:
                    async for data in response.aiter_bytes():
                        stream.write(data)
                expected = response.headers.get("content-length")
                if expected and str(temp.stat().st_size) != expected:
                    raise TelaError("视频传输不完整", "TELA_DOWNLOAD_FAILED")
            with temp.open("rb") as stream:
                if stream.read(12)[4:8] != b"ftyp":
                    raise TelaError("Tela 未返回有效的 MP4", "TELA_DOWNLOAD_FAILED")
            temp.replace(target)
        except httpx.HTTPError as exc:
            raise TelaError("下载 Tela 视频失败，请重试下载", "TELA_DOWNLOAD_FAILED") from exc
        finally:
            temp.unlink(missing_ok=True)

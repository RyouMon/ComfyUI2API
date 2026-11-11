from __future__ import annotations

import asyncio
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlencode

import httpx

from .config import Settings


_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".gif"}


class ComfyUIError(RuntimeError):
    def __init__(self, message: str, code: str = "COMFYUI_ERROR"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ComfyOutput:
    filename: str
    subfolder: str
    output_type: str
    mime_type: str
    data: bytes


class ComfyUIClient:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        base_url: str | None = None,
        bearer_token: str | None = None,
        client_id: str = "comfyui2api",
    ):
        self.settings = settings
        self.base_url = (base_url or settings.comfyui_base_url).rstrip("/")
        self.bearer_token = bearer_token if bearer_token is not None else settings.comfyui_bearer_token
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._client_id = client_id

    async def start(self) -> None:
        if self._client is None:
            timeout = httpx.Timeout(self.settings.comfyui_timeout_seconds)
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=timeout,
                headers=self._headers(),
                transport=self._transport,
            )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        return headers

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("ComfyUIClient 尚未启动")
        return self._client

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self.client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise ComfyUIError("ComfyUI 请求超时", "COMFYUI_TIMEOUT") from exc
        except httpx.RequestError as exc:
            raise ComfyUIError("无法连接 ComfyUI", "COMFYUI_UNAVAILABLE") from exc
        if response.status_code >= 400:
            if response.status_code in {401, 403}:
                code = "COMFYUI_AUTH"
                message = "ComfyUI 鉴权失败"
            else:
                code = "COMFYUI_HTTP"
                message = f"ComfyUI 返回 HTTP {response.status_code}"
            try:
                payload = response.json()
                detail = payload.get("error") if isinstance(payload, dict) else None
                if isinstance(detail, dict):
                    detail = detail.get("message") or detail.get("details")
                if isinstance(detail, str) and detail.strip():
                    message += f"：{detail.strip()[:1000]}"
            except (ValueError, TypeError):
                body = response.text.strip()
                if body:
                    message += f"：{body[:1000]}"
            raise ComfyUIError(message, code)
        return response

    async def system_stats(self) -> dict[str, Any]:
        response = await self._request("GET", "/system_stats")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError("ComfyUI system_stats 不是有效 JSON", "COMFYUI_PROTOCOL") from exc
        if not isinstance(payload, dict):
            raise ComfyUIError("ComfyUI system_stats 返回结构无效", "COMFYUI_PROTOCOL")
        return payload

    async def queue_status(self) -> dict[str, Any]:
        response = await self._request("GET", "/queue")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError("ComfyUI queue 不是有效 JSON", "COMFYUI_PROTOCOL") from exc
        if not isinstance(payload, dict) or any(not isinstance(payload.get(k), list) for k in ("queue_running", "queue_pending")):
            raise ComfyUIError("ComfyUI queue 返回结构无效", "COMFYUI_PROTOCOL")
        return payload

    async def upload(self, path: Path, subfolder: str) -> dict[str, str]:
        mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        try:
            with path.open("rb") as handle:
                files = {"image": (path.name, handle, mime_type)}
                data = {"subfolder": subfolder, "type": "input", "overwrite": "true"}
                response = await self._request("POST", "/upload/image", data=data, files=files)
        except OSError as exc:
            raise ComfyUIError(f"读取任务输入文件失败：{path.name}", "INPUT_FILE_ERROR") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError("ComfyUI 上传响应不是有效 JSON", "COMFYUI_PROTOCOL") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("name"), str):
            raise ComfyUIError("ComfyUI 上传响应缺少文件名", "COMFYUI_PROTOCOL")
        returned_subfolder = str(payload.get("subfolder") or subfolder).replace("\\", "/").strip("/")
        return {
            "filename": f"{returned_subfolder}/{payload['name']}" if returned_subfolder else payload["name"],
            "name": payload["name"],
            "subfolder": returned_subfolder,
            "type": str(payload.get("type") or "input"),
        }

    async def submit(self, graph: dict[str, Any], prompt_id: str) -> str:
        payload = {"prompt": graph, "prompt_id": prompt_id, "client_id": self._client_id}
        response = await self._request("POST", "/prompt", json=payload)
        try:
            result = response.json()
        except ValueError as exc:
            raise ComfyUIError("ComfyUI 提交响应不是有效 JSON", "COMFYUI_PROTOCOL") from exc
        if not isinstance(result, dict) or not isinstance(result.get("prompt_id"), str):
            node_errors = result.get("node_errors") if isinstance(result, dict) else None
            detail = f"：{node_errors}" if node_errors else ""
            raise ComfyUIError(f"ComfyUI 拒绝工作流{detail}"[:4000], "COMFYUI_VALIDATION")
        return result["prompt_id"]

    async def cancel_job(self, prompt_id: str) -> bool:
        """Cancel one ComfyUI job without falling back to a global interrupt."""
        path = f"/api/jobs/{quote(prompt_id, safe='')}/cancel"
        response = await self._request("POST", path)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError("ComfyUI 取消响应不是有效 JSON", "COMFYUI_PROTOCOL") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("cancelled"), bool):
            raise ComfyUIError("ComfyUI 取消响应缺少 cancelled 字段", "COMFYUI_PROTOCOL")
        return bool(payload["cancelled"])

    async def history(self, prompt_id: str) -> dict[str, Any]:
        response = await self._request("GET", f"/history/{prompt_id}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError("ComfyUI history 响应不是有效 JSON", "COMFYUI_PROTOCOL") from exc
        if not isinstance(payload, dict):
            raise ComfyUIError("ComfyUI history 返回结构无效", "COMFYUI_PROTOCOL")
        record = payload.get(prompt_id)
        return record if isinstance(record, dict) else {}

    async def wait_for_video(
        self,
        prompt_id: str,
        progress_callback: Any = None,
        output_node_id: str = "7",
        should_stop: Callable[[], bool] | None = None,
        media_type: str = "video",
    ) -> list[ComfyOutput]:
        deadline = asyncio.get_running_loop().time() + self.settings.task_timeout_seconds
        while True:
            if should_stop is not None and should_stop():
                return []
            if asyncio.get_running_loop().time() >= deadline:
                raise ComfyUIError("等待 ComfyUI 视频结果超时", "COMFYUI_TIMEOUT")
            record = await self.history(prompt_id)
            status = record.get("status") if isinstance(record.get("status"), dict) else {}
            status_name = str(status.get("status_str") or "").lower()
            if status_name in {"error", "failed", "failure"}:
                messages = status.get("messages")
                detail = str(messages)[-1500:] if messages else "ComfyUI 未提供失败原因"
                raise ComfyUIError(f"ComfyUI 工作流执行失败：{detail}", "COMFYUI_JOB_FAILED")
            outputs = record.get("outputs")
            files = self._collect_video_files(outputs, output_node_id, media_type)
            if files and (bool(status.get("completed")) or status_name in {"success", "completed", "done", ""}):
                downloaded: list[ComfyOutput] = []
                for item in files:
                    data, mime_type = await self._download(item)
                    downloaded.append(
                        ComfyOutput(
                            filename=item["filename"],
                            subfolder=item.get("subfolder", ""),
                            output_type=item.get("type", "output"),
                            mime_type=mime_type,
                            data=data,
                        )
                    )
                if downloaded:
                    if progress_callback is not None:
                        await progress_callback(95)
                    return downloaded
            if status_name in {"success", "completed", "done"} and status.get("completed") and not files:
                raise ComfyUIError("ComfyUI 已完成，但指定输出节点没有返回产物", "COMFYUI_NO_OUTPUT")
            if progress_callback is not None:
                await progress_callback(25)
            await asyncio.sleep(self.settings.poll_seconds)

    async def _download(self, item: dict[str, str]) -> tuple[bytes, str]:
        params = {
            "filename": item["filename"],
            "subfolder": item.get("subfolder", ""),
            "type": item.get("type", "output"),
        }
        response = await self._request("GET", "/view?" + urlencode(params))
        content_type = response.headers.get("content-type", "video/mp4").split(";", 1)[0].strip()
        return response.content, content_type or "video/mp4"

    @staticmethod
    def _collect_video_files(value: Any, preferred_node_id: str = "7", media_type: str = "video") -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()

        def visit(node: Any) -> None:
            if isinstance(node, dict):
                filename = node.get("filename")
                if isinstance(filename, str) and Path(filename).suffix.lower() in ({".png", ".jpg", ".jpeg", ".webp"} if media_type == "image" else _VIDEO_SUFFIXES):
                    item = {
                        "filename": filename,
                        "subfolder": str(node.get("subfolder") or "").replace("\\", "/").strip("/"),
                        "type": str(node.get("type") or "output"),
                    }
                    key = (item["filename"], item["subfolder"], item["type"])
                    if key not in seen:
                        seen.add(key)
                        found.append(item)
                for child in node.values():
                    visit(child)
            elif isinstance(node, list):
                for child in node:
                    visit(child)

        if isinstance(value, dict) and preferred_node_id in value:
            visit(value[preferred_node_id])
        return found


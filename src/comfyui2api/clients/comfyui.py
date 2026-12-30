from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

import httpx

from comfyui2api.core.config import Settings
from comfyui2api.workflows.ui import api_graph_to_ui_workflow

_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".gif"}


def _node_error_items(errors: list) -> list[str]:
    items: list[str] = []
    for err in errors[:3]:
        if isinstance(err, dict):
            msg = str(err.get("message") or "").strip()
            det = str(err.get("details") or "").strip()
            items.append(
                f"{msg}: {det}" if msg and det and det != msg else (det or msg)
            )
        elif err:
            items.append(str(err))
    return items


def _format_node_errors(node_errors: Any) -> str:
    if not isinstance(node_errors, dict) or not node_errors:
        return ""
    parts: list[str] = []
    for node_id, info in node_errors.items():
        if not isinstance(info, dict):
            parts.append(f"节点 {node_id}: {info}")
            continue
        class_type = str(info.get("class_type") or "").strip()
        header = f"节点 {node_id} ({class_type})" if class_type else f"节点 {node_id}"
        errors = info.get("errors")
        if isinstance(errors, list) and errors:
            items = _node_error_items(errors)
            if items:
                parts.append(f"{header}: {'; '.join(items)}")
                continue
        parts.append(header)
    return "；".join(parts)


def prompt_in_queue(queue: dict[str, Any], prompt_id: str) -> bool:
    """ComfyUI queue records carry the prompt ID at position 1."""
    for name in ("queue_running", "queue_pending"):
        for item in queue.get(name, []):
            if isinstance(item, list) and len(item) > 1 and str(item[1]) == prompt_id:
                return True
    return False


from comfyui2api.core.exceptions import ComfyUIError as ComfyUIError


@dataclass(frozen=True)
class ComfyOutput:
    filename: str
    subfolder: str
    output_type: str
    mime_type: str
    data: bytes


def _raise_http_error(response: httpx.Response) -> None:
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
        node_summary = _format_node_errors(
            payload.get("node_errors") if isinstance(payload, dict) else None
        )
        if node_summary:
            message += f"（{node_summary[:1000]}）"
    except (ValueError, TypeError):
        body = response.text.strip()
        if body:
            message += f"：{body[:1000]}"
    raise ComfyUIError(message, code)


def _progress_value(raw: Any, prompt_id: str) -> int | None:
    if isinstance(raw, bytes):
        return None
    try:
        message = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(message, dict):
        return None
    data = message.get("data")
    if not isinstance(data, dict) or str(data.get("prompt_id") or "") != prompt_id:
        return None
    if message.get("type") != "progress":
        return None
    try:
        current = float(data.get("value"))
        maximum = float(data.get("max"))
    except (TypeError, ValueError):
        return None
    if maximum <= 0:
        return None
    value = max(0, min(99, round(current / maximum * 100)))
    return value


class ComfyUIClient:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        base_url: str | None = None,
        bearer_token: str | None = None,
        auth_mode: str = "bearer",
        auth_username: str = "comfyui",
        proxy_url: str | None = None,
        tls_verify: bool = True,
        client_id: str = "comfyui2api",
    ):
        self.settings = settings
        self.base_url = (base_url or settings.comfyui_base_url).rstrip("/")
        self.bearer_token = (
            bearer_token if bearer_token is not None else settings.comfyui_bearer_token
        )
        self.auth_mode = (auth_mode or "bearer").strip().lower()
        self.auth_username = (auth_username or "comfyui").strip()
        self.proxy_url = (proxy_url or "").strip() or None
        self.tls_verify = bool(tls_verify)
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._client_id = client_id
        # ComfyUI routes websocket events by the client_id supplied to
        # /prompt. Keep a unique id for each submitted prompt so concurrent
        # tasks cannot replace one another's websocket session.
        self._prompt_client_ids: dict[str, str] = {}
        self._object_info_cache: dict[str, dict[str, Any] | None] = {}

    async def start(self) -> None:
        if self._client is None:
            timeout = httpx.Timeout(self.settings.comfyui_timeout_seconds)
            options: dict[str, Any] = {
                "base_url": self.base_url,
                "timeout": timeout,
                "headers": self._headers(),
                "auth": self._auth(),
                "verify": self.tls_verify,
                # LAN connections must not unexpectedly inherit a process-wide
                # HTTP(S)_PROXY. An explicitly configured per-instance proxy is
                # still passed below.
                "trust_env": False,
                "transport": self._transport,
            }
            # A custom transport (MockTransport in tests) owns connection routing;
            # httpx otherwise tries to route it through the proxy separately.
            if self._transport is None:
                options["proxy"] = self.proxy_url
            self._client = httpx.AsyncClient(**options)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.auth_mode == "bearer" and self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        return headers

    def _auth(self) -> httpx.AuthTypes | None:
        if self.auth_mode == "basic" and self.bearer_token:
            return (self.auth_username or "comfyui", self.bearer_token)
        return None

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
            _raise_http_error(response)
        return response

    async def system_stats(self) -> dict[str, Any]:
        response = await self._request("GET", "/system_stats")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError(
                "ComfyUI system_stats 不是有效 JSON", "COMFYUI_PROTOCOL"
            ) from exc
        if not isinstance(payload, dict):
            raise ComfyUIError("ComfyUI system_stats 返回结构无效", "COMFYUI_PROTOCOL")
        return payload

    async def queue_status(self) -> dict[str, Any]:
        response = await self._request("GET", "/queue")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError(
                "ComfyUI queue 不是有效 JSON", "COMFYUI_PROTOCOL"
            ) from exc
        if not isinstance(payload, dict) or any(
            not isinstance(payload.get(k), list)
            for k in ("queue_running", "queue_pending")
        ):
            raise ComfyUIError("ComfyUI queue 返回结构无效", "COMFYUI_PROTOCOL")
        return payload

    async def upload(self, path: Path, subfolder: str) -> dict[str, str]:
        mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        try:
            with path.open("rb") as handle:
                files = {"image": (path.name, handle, mime_type)}
                data = {"subfolder": subfolder, "type": "input", "overwrite": "true"}
                response = await self._request(
                    "POST", "/upload/image", data=data, files=files
                )
        except OSError as exc:
            raise ComfyUIError(
                f"读取任务输入文件失败：{path.name}", "INPUT_FILE_ERROR"
            ) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError(
                "ComfyUI 上传响应不是有效 JSON", "COMFYUI_PROTOCOL"
            ) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("name"), str):
            raise ComfyUIError("ComfyUI 上传响应缺少文件名", "COMFYUI_PROTOCOL")
        returned_subfolder = (
            str(payload.get("subfolder") or subfolder).replace("\\", "/").strip("/")
        )
        return {
            "filename": f"{returned_subfolder}/{payload['name']}"
            if returned_subfolder
            else payload["name"],
            "name": payload["name"],
            "subfolder": returned_subfolder,
            "type": str(payload.get("type") or "input"),
        }

    async def _fetch_object_info(self, graph: dict[str, Any]) -> dict[str, Any]:
        class_types = {
            node["class_type"]
            for node in graph.values()
            if isinstance(node, dict)
            and isinstance(node.get("class_type"), str)
            and node["class_type"]
        }
        missing = sorted(ct for ct in class_types if ct not in self._object_info_cache)
        if missing:

            async def fetch_one(class_type: str) -> tuple[str, dict[str, Any] | None]:
                try:
                    response = await self._request(
                        "GET", f"/object_info/{quote(class_type, safe='')}"
                    )
                    payload = response.json()
                    if isinstance(payload, dict) and isinstance(
                        payload.get(class_type), dict
                    ):
                        return class_type, payload[class_type]
                except (ComfyUIError, ValueError, TypeError):
                    pass
                return class_type, None

            for class_type, info in await asyncio.gather(
                *(fetch_one(ct) for ct in missing)
            ):
                self._object_info_cache[class_type] = info

        return {
            ct: info
            for ct in class_types
            if isinstance((info := self._object_info_cache.get(ct)), dict)
        }

    async def submit(
        self,
        graph: dict[str, Any],
        prompt_id: str,
        *,
        ui_workflow: dict[str, Any] | None = None,
    ) -> str:
        client_id = f"{self._client_id}-{uuid.uuid4().hex}"
        self._prompt_client_ids[prompt_id] = client_id
        workflow = (
            ui_workflow
            if isinstance(ui_workflow, dict)
            else api_graph_to_ui_workflow(graph, await self._fetch_object_info(graph))
        )
        payload = {
            "prompt": graph,
            "prompt_id": prompt_id,
            "client_id": client_id,
            "extra_data": {"extra_pnginfo": {"workflow": workflow}},
        }
        try:
            response = await self._request("POST", "/prompt", json=payload)
        except ComfyUIError as exc:
            # A timeout can mean that ComfyUI accepted the request. Keep the
            # id for wait_for_video() so it can still attach to the matching
            # websocket while the caller resumes by prompt_id.
            if exc.code not in {"COMFYUI_TIMEOUT", "COMFYUI_UNAVAILABLE"}:
                self._prompt_client_ids.pop(prompt_id, None)
            raise
        except Exception:
            self._prompt_client_ids.pop(prompt_id, None)
            raise
        try:
            result = response.json()
        except ValueError as exc:
            self._prompt_client_ids.pop(prompt_id, None)
            raise ComfyUIError(
                "ComfyUI 提交响应不是有效 JSON", "COMFYUI_PROTOCOL"
            ) from exc
        if not isinstance(result, dict) or not isinstance(result.get("prompt_id"), str):
            self._prompt_client_ids.pop(prompt_id, None)
            node_errors = (
                result.get("node_errors") if isinstance(result, dict) else None
            )
            detail = f"：{node_errors}" if node_errors else ""
            raise ComfyUIError(
                f"ComfyUI 拒绝工作流{detail}"[:4000], "COMFYUI_VALIDATION"
            )
        actual_prompt_id = result["prompt_id"]
        if actual_prompt_id != prompt_id:
            self._prompt_client_ids.pop(prompt_id, None)
        self._prompt_client_ids[actual_prompt_id] = client_id
        return actual_prompt_id

    async def cancel_job(self, prompt_id: str) -> bool:
        """Cancel one ComfyUI job without falling back to a global interrupt."""
        path = f"/api/jobs/{quote(prompt_id, safe='')}/cancel"
        response = await self._request("POST", path)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError(
                "ComfyUI 取消响应不是有效 JSON", "COMFYUI_PROTOCOL"
            ) from exc
        if not isinstance(payload, dict) or not isinstance(
            payload.get("cancelled"), bool
        ):
            raise ComfyUIError(
                "ComfyUI 取消响应缺少 cancelled 字段", "COMFYUI_PROTOCOL"
            )
        return bool(payload["cancelled"])

    async def queued_after_cancel(self, prompt_id: str) -> bool:
        # The cancellation API distinguishes an unverifiable queue from a
        # general ComfyUI protocol error. Preserve its existing error code.
        queue = (await self._request("GET", "/queue")).json()
        if not isinstance(queue, dict) or not all(
            key in queue for key in ("queue_running", "queue_pending")
        ):
            raise ComfyUIError("无法核实任务是否已停止", "CANCEL_UNCONFIRMED")
        return prompt_in_queue(queue, prompt_id)

    async def history(self, prompt_id: str) -> dict[str, Any]:
        response = await self._request("GET", f"/history/{prompt_id}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyUIError(
                "ComfyUI history 响应不是有效 JSON", "COMFYUI_PROTOCOL"
            ) from exc
        if not isinstance(payload, dict):
            raise ComfyUIError("ComfyUI history 返回结构无效", "COMFYUI_PROTOCOL")
        record = payload.get(prompt_id)
        return record if isinstance(record, dict) else {}

    @classmethod
    def history_files(
        cls, record: dict, output_node_id: str, media_type: str
    ) -> list[dict[str, str]]:
        """Use the same terminal evidence for normal polling and cancellation recovery."""
        status = record.get("status") if isinstance(record.get("status"), dict) else {}
        name = str(status.get("status_str") or "").lower()
        if name in {"error", "failed", "failure"}:
            messages = status.get("messages")
            detail = str(messages)[-1500:] if messages else "ComfyUI 未提供失败原因"
            raise ComfyUIError(
                f"ComfyUI 工作流执行失败：{detail}", "COMFYUI_JOB_FAILED"
            )
        files = cls._collect_video_files(
            record.get("outputs"), output_node_id, media_type
        )
        if files and (
            status.get("completed") or name in {"success", "completed", "done", ""}
        ):
            return files
        if (
            name in {"success", "completed", "done"}
            and status.get("completed")
            and not files
        ):
            raise ComfyUIError(
                "ComfyUI 已完成，但指定输出节点没有返回产物", "COMFYUI_NO_OUTPUT"
            )
        return []

    async def _fetch_output(self, item: dict[str, str]) -> ComfyOutput:
        data, mime_type = await self._download(item)
        return ComfyOutput(
            filename=item["filename"],
            subfolder=item.get("subfolder", ""),
            output_type=item.get("type", "output"),
            mime_type=mime_type,
            data=data,
        )

    async def wait_for_video(
        self,
        prompt_id: str,
        progress_callback: Any = None,
        output_node_id: str = "7",
        should_stop: Callable[[], bool] | None = None,
        media_type: str = "video",
    ) -> list[ComfyOutput]:
        progress_task = (
            asyncio.create_task(
                self._watch_progress(
                    prompt_id,
                    progress_callback,
                    client_id=self._prompt_client_ids.get(prompt_id, self._client_id),
                )
            )
            if progress_callback is not None
            else None
        )
        deadline = (
            asyncio.get_running_loop().time() + self.settings.task_timeout_seconds
        )
        try:
            while True:
                if should_stop is not None and should_stop():
                    return []
                if asyncio.get_running_loop().time() >= deadline:
                    raise ComfyUIError("等待 ComfyUI 视频结果超时", "COMFYUI_TIMEOUT")
                record = await self.history(prompt_id)
                files = self.history_files(record, output_node_id, media_type)
                if files:
                    return [await self._fetch_output(item) for item in files]
                await asyncio.sleep(self.settings.poll_seconds)
        finally:
            self._prompt_client_ids.pop(prompt_id, None)
            if progress_task is not None:
                progress_task.cancel()
                await asyncio.gather(progress_task, return_exceptions=True)

    def _websocket_url(self, client_id: str) -> str:
        parsed = urlsplit(self.base_url)
        scheme = "wss" if parsed.scheme.lower() == "https" else "ws"
        path = parsed.path.rstrip("/") + "/ws"
        query = urlencode({"clientId": client_id})
        return urlunsplit((scheme, parsed.netloc, path or "/ws", query, ""))

    def _websocket_headers(self) -> dict[str, str]:
        if not self.bearer_token:
            return {}
        if self.auth_mode == "basic":
            value = base64.b64encode(
                f"{self.auth_username}:{self.bearer_token}".encode()
            ).decode("ascii")
            return {"Authorization": f"Basic {value}"}
        if self.auth_mode == "bearer":
            return {"Authorization": f"Bearer {self.bearer_token}"}
        return {}

    def _websocket_ssl(self) -> ssl.SSLContext | None:
        if not self.base_url.lower().startswith("https://"):
            return None
        context = ssl.create_default_context()
        if not self.tls_verify:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        return context

    async def _watch_progress(
        self, prompt_id: str, callback: Any, *, client_id: str
    ) -> None:
        """Forward ComfyUI websocket progress events to the task store.

        The websocket is deliberately best-effort. ComfyUI versions and
        authentication plugins differ in websocket support; history polling
        remains the authoritative completion/error path when this connection
        cannot be established or is interrupted.
        """
        if callback is None:
            return
        try:
            import websockets

            kwargs: dict[str, Any] = {
                "additional_headers": self._websocket_headers() or None,
                "open_timeout": min(
                    10.0, max(1.0, float(self.settings.comfyui_timeout_seconds))
                ),
                # httpx disables ambient proxy variables for LAN instances;
                # mirror that behavior for the websocket client.
                "proxy": self.proxy_url,
            }
            ssl_context = self._websocket_ssl()
            if ssl_context is not None:
                kwargs["ssl"] = ssl_context
            async with websockets.connect(
                self._websocket_url(client_id), **kwargs
            ) as socket:
                async for raw in socket:
                    value = _progress_value(raw, prompt_id)
                    if value is not None:
                        await callback(value)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Never turn a websocket-only problem into a failed generation;
            # wait_for_video() continues its history polling loop.
            return

    async def _download(self, item: dict[str, str]) -> tuple[bytes, str]:
        params = {
            "filename": item["filename"],
            "subfolder": item.get("subfolder", ""),
            "type": item.get("type", "output"),
        }
        response = await self._request("GET", "/view?" + urlencode(params))
        content_type = (
            response.headers.get("content-type", "video/mp4").split(";", 1)[0].strip()
        )
        return response.content, content_type or "video/mp4"

    @staticmethod
    def _collect_video_files(
        value: Any, preferred_node_id: str = "7", media_type: str = "video"
    ) -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()
        suffixes = (
            {".png", ".jpg", ".jpeg", ".webp"}
            if media_type == "image"
            else _VIDEO_SUFFIXES
        )

        def visit(node: Any) -> None:
            if isinstance(node, dict):
                filename = node.get("filename")
                if (
                    isinstance(filename, str)
                    and Path(filename).suffix.lower() in suffixes
                ):
                    item = {
                        "filename": filename,
                        "subfolder": str(node.get("subfolder") or "")
                        .replace("\\", "/")
                        .strip("/"),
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

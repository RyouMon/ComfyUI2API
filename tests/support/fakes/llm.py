from __future__ import annotations

import json

import httpx


class ContextIRTransport:
    def __init__(self, content: str = '{"ok":true}') -> None:
        self.content = content
        self.requests: list[dict] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        self.requests.append(payload)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": self.content}}]},
            request=request,
        )

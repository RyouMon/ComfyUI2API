from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from typing import Any

from fastapi import Request

from comfyui2api.mcp.catalog import DEFAULT_PROTOCOL_VERSION

MAX_SESSIONS = 512


class _SessionRegistry:
    """Bounded registry for Streamable HTTP and legacy SSE MCP sessions.

    All durable generation state lives in SQLite via ``TaskManager``, so
    unknown non-deleted Streamable HTTP session IDs are transparently adopted
    across container restarts while explicitly ``DELETE``d session IDs return
    HTTP 404 as required by the MCP Streamable HTTP specification.
    """

    def __init__(self, max_sessions: int = MAX_SESSIONS) -> None:
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._deleted: OrderedDict[str, float] = OrderedDict()
        self._sse_queues: dict[str, asyncio.Queue[dict[str, Any] | None]] = {}

    def create(self, protocol_version: str) -> str:
        session_id = uuid.uuid4().hex
        self._put(session_id, protocol_version)
        return session_id

    def _put(self, session_id: str, protocol_version: str) -> dict[str, Any]:
        self._deleted.pop(session_id, None)
        state = {
            "id": session_id,
            "protocol_version": protocol_version,
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        self._sessions[session_id] = state
        self._sessions.move_to_end(session_id)
        while len(self._sessions) > self._max_sessions:
            self._sessions.popitem(last=False)
        return state

    def is_deleted(self, session_id: str) -> bool:
        return session_id in self._deleted

    def touch_or_adopt(self, session_id: str | None, fallback_version: str = DEFAULT_PROTOCOL_VERSION) -> dict[str, Any] | None:
        if not session_id:
            return None
        if session_id in self._deleted:
            return None
        existing = self._sessions.get(session_id)
        if existing is not None:
            existing["updated_at"] = time.time()
            self._sessions.move_to_end(session_id)
            return existing
        return self._put(session_id, fallback_version)

    def delete(self, session_id: str) -> bool:
        existed = self._sessions.pop(session_id, None) is not None
        queue = self._sse_queues.pop(session_id, None)
        if queue is not None:
            queue.put_nowait(None)
            existed = True
        self._deleted[session_id] = time.time()
        while len(self._deleted) > self._max_sessions:
            self._deleted.popitem(last=False)
        return existed

    def open_sse(self) -> tuple[str, asyncio.Queue[dict[str, Any] | None]]:
        session_id = self.create( "2024-11-05")
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._sse_queues[session_id] = queue
        return session_id, queue

    def get_sse(self, session_id: str) -> asyncio.Queue[dict[str, Any] | None] | None:
        return self._sse_queues.get(session_id)

    def close_sse(self, session_id: str) -> None:
        self._sse_queues.pop(session_id, None)
        self._sessions.pop(session_id, None)


def _registry(request: Request) -> _SessionRegistry:
    reg = getattr(request.app.state, "mcp_sessions", None)
    if reg is None:
        reg = _SessionRegistry()
        request.app.state.mcp_sessions = reg
    return reg

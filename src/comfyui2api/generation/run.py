"""State shared by the stages of one worker attempt."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from comfyui2api.persistence.admin import AdminRepository
from comfyui2api.core.config import Settings
from comfyui2api.persistence.tasks import TaskStore
from comfyui2api.generation.task_views import TERMINAL_STATUSES


@asynccontextmanager
async def active_task(
    store: TaskStore, task_id: str, changed: asyncio.Condition,
) -> AsyncIterator[dict[str, Any] | None]:
    """Serialize worker commits with cancellation, yielding None if the task ended."""
    async with changed:
        row = store.get(task_id)
        # The monitor may discover that the prompt finished before cancellation.
        # Release the lock while waiting and keep the result in the same worker.
        while row and row["status"] == "cancelling":
            await changed.wait()
            row = store.get(task_id)
        yield row if row and row["status"] not in TERMINAL_STATUSES else None


@dataclass
class TaskRun:
    task_id: str
    request: dict[str, Any] = field(repr=False)
    settings: Settings = field(repr=False)
    store: TaskStore
    admin: AdminRepository | None
    changed: asyncio.Condition
    folder: Path = field(init=False)

    def __post_init__(self) -> None:
        self.folder = self.settings.task_dir(self.task_id)

    def current(self) -> dict[str, Any] | None:
        return self.store.get(self.task_id)

    def active(self):
        return active_task(self.store, self.task_id, self.changed)

    def is_cancelled(self) -> bool:
        row = self.current()
        return row is not None and row["status"] in {"cancelling", "cancelled"}

    def update(self, **fields: Any) -> dict[str, Any] | None:
        """All worker writes must yield to cancellation or an existing terminal state."""
        return self.store.update_if_active(self.task_id, **fields)

    def save_request(self, **fields: Any) -> bool:
        return self.update(request_json=json.dumps(self.request, ensure_ascii=False), **fields) is not None

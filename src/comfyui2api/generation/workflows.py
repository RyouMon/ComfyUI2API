"""Upload the right media and build a workflow only when a new prompt is needed."""
from __future__ import annotations

import json
from pathlib import Path

from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.core.paths import task_input_path
from comfyui2api.generation.run import TaskRun
from comfyui2api.workflows.builder import build_graph, order_custom_combo_inputs
from comfyui2api.workflows.images import build_image_graph

Uploads = dict[str, list[dict[str, str]]]


class WorkflowBuilder:
    def __init__(self, run: TaskRun, client: ComfyUIClient):
        self.run = run
        self.client = client
        self._uploaded: Uploads | None = None

    async def _upload_inputs(self) -> Uploads | None:
        run = self.run
        if not run.update(stage="preparing_inputs"):
            return None
        uploaded: Uploads = {"images": [], "videos": [], "audios": []}
        for field, files in uploaded.items():
            for item in run.request.get(field) or []:
                if run.is_cancelled():
                    return None
                path = task_input_path(run.folder, item)
                files.append(await self.client.upload(path, f"comfyui2api/{run.task_id}"))
        return uploaded

    async def build(self, kind: str, index: int) -> dict | None:
        # All outputs in an image batch reuse the same uploads, but not the seed.
        if self._uploaded is None:
            self._uploaded = await self._upload_inputs()
        if self._uploaded is None or not self.run.update(stage="preparing_workflow"):
            return None
        if kind == "image":
            graph, meta = build_image_graph(self.run.request, self._uploaded, self.run.task_id, index)
        else:
            graph, meta = self._video_graph(self._uploaded, self.run.task_id)
        return self._record(graph, meta)

    async def build_chunk(self, number: int, chunk: dict) -> dict | None:
        run = self.run
        if not run.update(stage="preparing_inputs"):
            return None
        path = run.folder / str(chunk["input_path"])
        video = await self.client.upload(path, f"comfyui2api/{run.task_id}/chunk-{number:02d}")
        if not run.update(stage="preparing_workflow"):
            return None
        uploaded = {"images": [], "videos": [video], "audios": []}
        graph, meta = self._video_graph(uploaded, f"{run.task_id}_chunk_{number:02d}")
        meta["chunking"] = {
            "enabled": True, "total_chunks": len(run.request["video_chunks"]), "current_chunk": number,
        }
        return self._record(graph, meta)

    def _video_graph(self, uploaded: Uploads, task_id: str) -> tuple[dict, dict]:
        request = self.run.request
        return build_graph(
            Path(str(request.get("workflow_template_path") or self.run.settings.workflow_template_path)),
            request=request,
            uploaded_media=uploaded,
            task_id=task_id,
            api_json=request.get("workflow_api_json"),
            input_bindings=request.get("workflow_input_bindings"),
        )

    def _record(self, graph: dict, meta: dict) -> dict:
        order_custom_combo_inputs(graph)
        for name, data in (("workflow.json", graph), ("workflow_metadata.json", meta)):
            (self.run.folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return graph

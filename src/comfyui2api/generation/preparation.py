"""Materialize inputs and prepare the prompt before the first upstream submission."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Coroutine
from typing import Any

from comfyui2api.workflows.aspect_ratio import resolve_auto_ratio_from_media
from comfyui2api.clients.llm import LLMError
from comfyui2api.media.storage import materialize_request
from comfyui2api.media.videos import prepare_video_inputs
from comfyui2api.generation import task_audit
from comfyui2api.generation.run import TaskRun

IRRunner = Callable[..., Coroutine[Any, Any, tuple[dict, dict]]]


async def prepare_inputs(run: TaskRun) -> bool:
    request = run.request
    if not request.get("inputs_prepared"):
        if not run.update(status="running", stage="preparing_inputs"):
            return False
        request = await materialize_request(
            request, run.settings, run.task_id, store=run.store, chat_admin=run.admin,
        )
        request = await prepare_video_inputs(request, run.folder)
        request["inputs_prepared"] = True
    elif request.get("requested_ratio") != "auto" or request.get("ratio_resolved"):
        return True

    # A retry can invalidate an IR-selected ratio while retaining the local media.
    run.request = await resolve_auto_ratio_from_media(request, run.folder)
    if not run.save_request():
        return False
    task_audit.prepared(run.admin, run.task_id, run.request)
    return True


def _ir_profile(run: TaskRun) -> dict:
    request = run.request
    profile = request.get("ir_model_snapshot")
    if not profile and run.admin:
        model_id = request.get("base_model_id", request["model"])
        profile = run.admin.get_with_secrets("video_models", model_id)
    if not profile:
        raise LLMError("模型配置不存在", "IR_CONFIG_MISSING")
    if request.get("ir_provider_id"):
        return {**profile, "ir_provider_id": request["ir_provider_id"]}
    return profile


async def prepare_prompt(run: TaskRun, runner: IRRunner, ir_tasks: dict[str, asyncio.Task]) -> bool:
    if not run.request.get("context_ir_enabled") or run.request.get("context_ir_completed"):
        return True
    profile = _ir_profile(run)
    if not run.update(stage="understanding_media"):
        return False

    async def progress(report: dict) -> None:
        stage = "writing_prompt" if report.get("status") == "complete" else "understanding_media"
        run.update(stage=stage)

    ir = asyncio.create_task(runner(
        settings=run.settings, admin=run.admin, model=profile, normalized=run.request,
        task_dir=run.folder, progress=progress,
    ))
    ir_tasks[run.task_id] = ir
    try:
        run.request, result = await ir
    except asyncio.CancelledError:
        # User cancellation stops this attempt. Worker shutdown must propagate.
        if run.is_cancelled():
            return False
        raise
    finally:
        ir_tasks.pop(run.task_id, None)

    (run.folder / "context_ir.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if not run.save_request(prompt=run.request["prompt"]):
        return False
    task_audit.prepared(run.admin, run.task_id, run.request, ir=result)
    return True

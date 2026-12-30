"""Run a batch of independent assets or a resumable sequence of video chunks."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from comfyui2api.clients.comfyui import ComfyOutput, ComfyUIClient, ComfyUIError
from comfyui2api.generation import task_audit
from comfyui2api.generation.outputs import VideoProbe, merged_asset, publish, save_asset, write_output
from comfyui2api.generation.run import TaskRun
from comfyui2api.generation.submission import ensure_prompt, wait_for_outputs
from comfyui2api.generation.workflows import WorkflowBuilder


async def generate_assets(
    run: TaskRun, client: ComfyUIClient, kind: str, assets: list[dict], *, probe: VideoProbe,
) -> None:
    total = run.request.get("n", 1) if kind == "image" else 1
    workflows = WorkflowBuilder(run, client)
    for index in range(len(assets), total):
        build = partial(workflows.build, kind, index)
        pid = await ensure_prompt(run, client, build, iteration=index + 1)
        if pid is None:
            return
        outputs = await wait_for_outputs(run, client, pid, kind=kind, completed=len(assets), total=total)
        async with run.active() as active:
            if not active:
                return
            assets.append(await save_asset(run, outputs, kind, index, probe))
            if not publish(run, assets, total, pid):
                return


def _chunk_exists(folder: Path, chunk: dict) -> bool:
    return bool(chunk.get("output_path")) and (folder / chunk["output_path"]).is_file()


def _completed_chunks(run: TaskRun) -> int:
    return sum(_chunk_exists(run.folder, chunk) for chunk in run.request["video_chunks"])


def _save_chunk(run: TaskRun, number: int, outputs: list[ComfyOutput]) -> bool:
    chunks = run.request["video_chunks"]
    if not outputs:
        raise ComfyUIError(f"第 {number}/{len(chunks)} 段超分未返回视频产物", "COMFYUI_NO_OUTPUT")
    output = outputs[0]
    ext = Path(output.filename).suffix or ".mp4"
    path = run.folder / "chunks" / f"chunk-{number:02d}-2k{ext}"
    write_output(path, output.data)
    chunks[number - 1]["output_path"] = path.relative_to(run.folder).as_posix()
    progress = int(_completed_chunks(run) / len(chunks) * 95)
    if not run.save_request(comfy_prompt_id=None, progress=progress):
        return False
    task_audit.prepared(run.admin, run.task_id, run.request)
    return True


async def generate_chunks(
    run: TaskRun, client: ComfyUIClient, *, merge: Callable[..., Awaitable[Path]], probe: VideoProbe,
) -> None:
    chunks = run.request["video_chunks"]
    workflows = WorkflowBuilder(run, client)
    for number, chunk in enumerate(chunks, start=1):
        if _chunk_exists(run.folder, chunk):
            continue
        build = partial(workflows.build_chunk, number, chunk)
        pid = await ensure_prompt(run, client, build, chunk_index=number, total_chunks=len(chunks))
        if pid is None:
            return
        outputs = await wait_for_outputs(
            run, client, pid, kind="video", completed=_completed_chunks(run), total=len(chunks), chunked=True,
        )
        async with run.active() as active:
            if not active or not _save_chunk(run, number, outputs):
                return

    # Merging can be slow. A cancellation while it runs must still win.
    if not run.update(stage="saving_outputs", progress=96):
        return
    source = run.request.get("video_chunk_source_path")
    destination = run.folder / "outputs" / "output-1.mp4"
    await merge(
        [run.folder / str(chunk["output_path"]) for chunk in chunks],
        chunks,
        original_source=run.folder / str(source) if source else None,
        destination=destination,
        has_audio=bool((run.request.get("input_video_meta") or {}).get("has_audio")),
    )
    asset = await merged_asset(run, destination, probe)
    async with run.active() as active:
        if active:
            publish(run, [asset], total=1, pid=None)

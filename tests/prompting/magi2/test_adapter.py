from __future__ import annotations

import json
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from comfyui2api.clients.llm import LLMError, OpenAICompatibleClient
from comfyui2api.main import create_app
from comfyui2api.prompting.guides import bundle
from tests.support.assertions import wait_task
from tests.support.factories import png_data_url
from tests.support.fakes.comfyui import DynamicComfyBackend
from tests.support.settings import make_settings


@pytest.fixture
def gateway(tmp_path):
    backend = DynamicComfyBackend()
    app = create_app(make_settings(tmp_path), httpx.MockTransport(backend))
    with TestClient(app) as client:
        presets = client.get("/admin/guide-presets").json()["data"]
        guide = next(g for g in presets if g["id"] == "magi-2")
        # A guide copy and a reimported skill can both have different database IDs.
        guide["id"] = "my-magi"
        guide["skills_json"][0]["id"] = "my-skill"
        response = client.post("/admin/model-guides", json=guide)
        assert response.status_code == 200, response.text
        admin = app.state.admin
        admin.upsert(
            "llm_providers",
            {
                "id": "test-llm",
                "name": "Test LLM",
                "kind": "local",
                "enabled": True,
                "base_url": "http://mock-llm/v1",
                "model": "test-model",
            },
        )
        fields = {"prompt": "", "ratio": "", "seconds": 0, "image_1": ""}
        admin.upsert(
            "video_models",
            {
                "id": "video-test",
                "name": "Test video",
                "enabled": True,
                "ir_provider_id": "test-llm",
                "context_ir_enabled": True,
                "config_json": {"guide_id": guide["id"]},
                "workflows": [
                    {
                        "id": "custom",
                        "name": "Test workflow",
                        "output_node_id": "7",
                        "comfyui_url": "http://mock-comfy",
                        "api_json": {
                            "1": {"class_type": "TestVideo", "inputs": fields},
                            "7": {
                                "class_type": "SaveVideo",
                                "inputs": {"video": ["1", 0]},
                            },
                        },
                        "input_bindings": [
                            {"key": key, "node_id": "1", "field": key} for key in fields
                        ],
                    }
                ],
            },
        )
        with patch.object(OpenAICompatibleClient, "complete") as llm:
            yield client, backend, app, llm


def submit(gateway, *roles, context_ir=True):
    client, _, _, _ = gateway
    content = [{"type": "text", "text": "风吹过写着「早安」的旗子"}]
    for role in roles:
        content.append(
            {
                "type": "image_url",
                "role": role,
                "image_url": {"url": png_data_url(60, 90)},
            }
        )
    response = client.post(
        "/v1/videos/generations",
        headers={"Idempotency-Key": "test-video"},
        json={
            "model": "video-test",
            "content": content,
            "ratio": "auto",
            "duration": 6,
            "context_ir": context_ir,
        },
    )
    assert response.status_code == 202, response.text
    return wait_task(client, response.json()["id"])


def test_should_scope_editable_templates_when_selecting_prompt_mode(gateway):
    client, _, app, _ = gateway
    model = {"config_json": {"guide_id": "my-magi"}}
    guide = client.get("/admin/model-guides/my-magi").json()
    files = {f["path"]: f for f in guide["skills_json"][0]["files"]}
    assert {
        "SKILL.md",
        "prompts/t2v.md",
        "prompts/i2v.md",
        "LICENSE",
        "NOTICE",
    } == files.keys()
    for mode, selected in (("text", "t2v"), ("first", "i2v")):
        _, text, used = bundle(
            app.state.admin, model, {"generation_mode": mode, "mode": "image"}
        )
        assert used[0]["official"] and used[0]["repository"] == "SandAI-org/MAGI-2"
        assert [f["path"] for f in used[0]["files"]] == [
            "SKILL.md",
            f"prompts/{selected}.md",
        ]
        assert files[f"prompts/{selected}.md"]["content"] in text
        for path in ("LICENSE", "NOTICE"):
            assert files[path]["content"] not in text
    files["prompts/i2v.md"]["content"] += "\nEdited rule"
    assert client.patch("/admin/model-guides/my-magi", json=guide).status_code == 200
    _, text, used = bundle(app.state.admin, model, {"mode": "image", "images": [{}]})
    assert "Edited rule" in text and not used[0]["official"]


def test_should_use_native_schema_and_ratio_when_generating_from_text(gateway):
    client, backend, _, llm = gateway
    llm.return_value = json.dumps(
        {
            "global_layer": {
                "description": "A flag waves.",
                "video_metadata": {"duration": 6, "aspect_ratio": "9:16"},
            },
            "dynamic_layer": {
                "timeline_segments": [
                    {"segment_basic_info": {"segment_description": "旗子上写着早安"}}
                ]
            },
        }
    )
    task = submit(gateway)
    assert task["status"] == "completed", task
    llm.assert_awaited_once()
    messages = llm.call_args.args[1]
    assert (
        llm.call_args.kwargs["response_format"]["json_schema"]["name"]
        == "T2VEnhanceResult"
    )
    assert "00:06.0" in messages[0]["content"]
    assert "风吹过" in messages[1]["content"] and "风吹过" not in messages[0]["content"]
    for token in (
        "{user_input_text}",
        "{variation_seed}",
        "shot_timeline",
        "H3",
        "prompt_sections",
    ):
        assert token not in str(messages)
    inputs = next(iter(backend.jobs.values()))["1"]["inputs"]
    assert inputs["ratio"] == "9:16" and inputs["seconds"] == 6
    assert inputs["prompt"].startswith("# global_layer\n\ndescription:A flag waves.")
    assert (
        "### timeline_segments1" in inputs["prompt"]
        and "旗子上写着早安" in inputs["prompt"]
    )
    ir = client.get(f"/v1/tasks/{task['id']}/details").json()["context_ir"]
    assert ir["selected_workflow_id"] == "custom"
    assert ir["revised_prompt"] == inputs["prompt"]


@pytest.mark.parametrize("separate_vision", [False, True])
def test_should_preserve_timeline_when_generating_from_first_frame(
    gateway, separate_vision
):
    client, backend, app, llm = gateway
    if separate_vision:
        app.state.admin.upsert(
            "video_models",
            {
                "config_json": {
                    "guide_id": "my-magi",
                    "media_understanding": {"vision_model": "vision-only"},
                },
            },
            "video-test",
        )
    llm.side_effect = [
        json.dumps({"description": "蓝色旗子", "uncertainties": []}),
        LLMError("LLM 返回 HTTP 400: json_schema unsupported", "LLM_HTTP"),
        json.dumps(
            {
                "global_caption": {"core_caption": "A blue flag waves."},
                "reference_bank": [],
                "shot_timeline": [
                    {"time_range_seconds": [0.0, 6.0], "shot_caption": "Cloth lifts."}
                ],
                "audio_event_timeline": [],
                "visible_text": [{"text": "早安"}],
                "generation_requirements": [],
            }
        ),
    ]
    task = submit(gateway, "first_frame")
    assert task["status"] == "completed", task
    assert llm.await_count == 3
    assert (
        llm.await_args_list[1].kwargs["response_format"]["json_schema"]["name"]
        == "I2VEnhanceResult"
    )
    assert llm.call_args.kwargs["response_format"] == {"type": "json_object"}
    messages = llm.call_args.args[1]
    content = messages[1]["content"]
    if separate_vision:
        assert isinstance(content, str)
    else:
        assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        content = content[0]["text"]
    assert "蓝色旗子" in content and "global_layer" not in str(messages)
    inputs = next(iter(backend.jobs.values()))["1"]["inputs"]
    assert inputs["image_1"] and inputs["ratio"] == "2:3"
    assert inputs["prompt"].startswith("# global_caption")
    assert (
        "time_range_seconds:0.0 | 6.0" in inputs["prompt"]
        and "text:早安" in inputs["prompt"]
    )
    assert "audio_event_timeline" not in inputs["prompt"]
    trace = json.loads(
        (app.state.settings.task_dir(task["id"]) / "ir_trace.json").read_text("utf-8")
    )
    assert trace["magi_mode"] == trace["skills"][0]["mode"] == "I2V"
    assert "h3_mode" not in trace
    assert "base64," not in str(trace)
    assert client.get(f"/v1/tasks/{task['id']}/details").json()["context_ir"][
        "reference_plan"
    ] == [{"type": "image", "index": 1}]


@pytest.mark.parametrize(
    "roles", [("reference_image",), ("last_frame",), ("first_frame", "last_frame"), ()]
)
def test_should_preserve_prompt_when_bypassing_or_using_unmatched_modes(gateway, roles):
    _, backend, _, llm = gateway
    task = submit(gateway, *roles, context_ir=bool(roles))
    assert task["status"] == "completed", task
    llm.assert_not_awaited()
    assert (
        next(iter(backend.jobs.values()))["1"]["inputs"]["prompt"]
        == "风吹过写着「早安」的旗子"
    )


def test_should_reject_submission_when_caption_is_incomplete(gateway):
    _, backend, app, llm = gateway
    llm.return_value = '{"global_layer":{"description":"A flag."}}'
    task = submit(gateway)
    assert task["status"] == "failed" and task["error"]["code"] == "IR_PROMPT_FORMAT"
    assert "dynamic_layer" in task["error"]["message"]
    assert not backend.jobs
    trace = json.loads(
        (app.state.settings.task_dir(task["id"]) / "ir_trace.json").read_text("utf-8")
    )
    assert trace["status"] == "failed"

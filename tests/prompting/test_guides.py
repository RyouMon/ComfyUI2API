from __future__ import annotations

from comfyui2api.prompting.guides import bundle


def test_should_isolate_instructions_when_selecting_model_and_mode(service):
    _, _, app = service
    admin = app.state.admin
    for name in ["a", "b"]:
        admin.upsert(
            "model_guides",
            {
                "id": name,
                "name": name,
                "system_prompt": name,
                "skills_json": [
                    {
                        "id": name + "-text",
                        "name": "text",
                        "content": name + " text only",
                        "modes": ["text"],
                        "enabled": True,
                    },
                    {
                        "id": name + "-edit",
                        "name": "edit",
                        "content": name + " edit only",
                        "modes": ["reference"],
                        "enabled": True,
                    },
                ],
            },
        )
    system, text, used = bundle(
        admin, {"config_json": {"guide_id": "a"}}, {"generation_mode": "text"}
    )
    assert (
        system == "a"
        and "a text only" in text
        and "b text" not in text
        and "edit only" not in text
    )
    assert used[0]["guide_id"] == "a"

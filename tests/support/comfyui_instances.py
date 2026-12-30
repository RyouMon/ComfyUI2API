from __future__ import annotations


def create(client, **patch):
    response = client.post(
        "/admin/comfyui-instances",
        json={
            "id": "test-instance",
            "name": "工作站",
            "base_url": "http://workstation:8188/",
            "comfyui_token": "test-secret",
            "enabled": True,
            **patch,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()

import pytest

from comfyui2api.core.exceptions import LLMError
from comfyui2api.prompting.image_ir import run_image_ir
from tests.support.settings import make_settings


@pytest.mark.anyio
async def test_should_abort_before_analysis_when_selected_provider_is_disabled(
    tmp_path, admin, monkeypatch
):
    monkeypatch.setattr(
        "comfyui2api.prompting.image_ir.bundle", lambda *args: ("system", "", [])
    )
    with pytest.raises(LLMError) as raised:
        await run_image_ir(
            settings=make_settings(tmp_path),
            admin=admin,
            model={"ir_provider_id": "missing"},
            normalized={},
            task_dir=tmp_path,
        )
    assert raised.value.code == "IR_PROVIDER_MISSING"
    assert not (tmp_path / "ir_trace.json").exists()

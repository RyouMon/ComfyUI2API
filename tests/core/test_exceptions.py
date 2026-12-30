import pytest

from comfyui2api.core.exceptions import (
    ComfyUIError,
    LLMError,
    MediaInputError,
    WorkflowError,
)


@pytest.mark.parametrize("error", [ComfyUIError, LLMError])
def test_should_preserve_diagnostic_code_when_mapping_client_errors(error):
    problem = error("details", "ORIGINAL")
    assert str(problem) == "details" and problem.code == "ORIGINAL"


def test_should_support_workflow_error_handlers_when_input_is_invalid():
    with pytest.raises(WorkflowError, match="missing"):
        raise MediaInputError("missing")

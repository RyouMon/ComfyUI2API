import pytest

from comfyui2api.persistence.bindings import normalise_bindings


def test_should_reject_duplicate_keys_when_workflow_targets_are_distinct():
    bindings = [{"key": "prompt", "node_id": str(i), "field": "text"} for i in [1, 2]]
    with pytest.raises(ValueError):
        normalise_bindings(bindings, None, "flow")

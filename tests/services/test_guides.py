import pytest

from comfyui2api.prompting.skills.official import SKILL_ID
from comfyui2api.services.guides import official_text


def test_should_deny_unlisted_files_when_reading_builtin_skills():
    for key, path in [("unknown", "SKILL.md"), (SKILL_ID, "../other.md")]:
        with pytest.raises(ValueError):
            official_text(key, path)

"""Resolve stored and public provider references in selection order."""
import json
from typing import Any


def provider_ids(profile: dict[str, Any]) -> list[str]:
    values = profile.get("ir_provider_ids", profile.get("ir_provider_ids_json"))
    if isinstance(values, str):
        values = json.loads(values)
    if values:
        return list(dict.fromkeys(values))
    return [profile["ir_provider_id"]] if profile.get("ir_provider_id") else []

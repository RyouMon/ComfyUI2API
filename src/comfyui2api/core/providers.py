"""Resolve stored and public provider references in selection order."""
import json
from typing import Any, Protocol


class ProviderReader(Protocol):
    """The prompt pipeline reads configuration without owning a database connection."""

    def get(self, table: str, item_id: str) -> dict[str, Any] | None: ...

    def get_with_secrets(self, table: str, item_id: str) -> dict[str, Any] | None: ...



def provider_ids(profile: dict[str, Any]) -> list[str]:
    values = profile.get("ir_provider_ids", profile.get("ir_provider_ids_json"))
    if isinstance(values, str):
        values = json.loads(values)
    if values:
        return list(dict.fromkeys(values))
    return [profile["ir_provider_id"]] if profile.get("ir_provider_id") else []

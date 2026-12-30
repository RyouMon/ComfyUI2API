"""Compact JSON for SQLite columns, including tolerant reads of older rows."""
import json
from typing import Any


def encode_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def config_object(value: Any, label: str) -> dict[str, Any]:
    """Writes must distinguish invalid JSON from a deliberately empty object."""
    message = f"{label}必须是 JSON 对象"
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
        if not isinstance(parsed, dict):
            raise ValueError(message)
        # Python also accepts NaN and infinities. These break SQLite JSON functions.
        json.dumps(parsed, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(message) from exc
    return dict(parsed)


def decode_json(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if not value:
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default

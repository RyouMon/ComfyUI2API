"""Timestamps shared by configuration writes and connection health reports."""
from datetime import datetime, timezone


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()

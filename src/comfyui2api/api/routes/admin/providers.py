from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from comfyui2api.api.routes.admin.models import _configuration_payload
from comfyui2api.api.security import require_auth as _check_auth
from comfyui2api.core.exceptions import LLMError
from comfyui2api.services.providers import check_provider


async def test_llm_provider(request: Request) -> dict[str, Any]:
    """Send a minimal request through an unsaved or saved LLM configuration."""
    _check_auth(request, request.app.state.settings)
    payload = await _configuration_payload(request)
    provider_id = str(payload.get("id") or "").strip()
    saved = request.app.state.admin.get_raw("llm_providers", provider_id) if provider_id else None
    started = time.perf_counter()
    try:
        provider = await check_provider(request.app.state.settings, payload, saved or {})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "LLM_CONFIG_INVALID", "message": str(exc)}) from exc
    except LLMError as exc:
        status_code = 422 if exc.code in {"LLM_CONFIG_INVALID", "LLM_KEY_MISSING"} else 504 if exc.code == "LLM_TIMEOUT" else 502
        raise HTTPException(status_code=status_code, detail={"code": exc.code, "message": str(exc)}) from exc

    return {
        "ok": True,
        "message": "连接成功",
        "provider_id": provider_id or None,
        "model": provider["model"],
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }


def register(router: APIRouter) -> None:
    router.add_api_route('/admin/llm-providers/test', test_llm_provider, methods=["POST"], include_in_schema=False)

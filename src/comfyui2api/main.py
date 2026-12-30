from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from comfyui2api.api.main import build_api
from comfyui2api.api.security import AuthService
from comfyui2api.clients.comfyui import ComfyUIClient
from comfyui2api.core.config import Settings
from comfyui2api.generation.manager import TaskManager
from comfyui2api.mcp.router import mcp_router
from comfyui2api.persistence.tasks import TaskStore
from comfyui2api.services.admin import AdminStore


def create_app(
    settings: Settings | None = None,
    comfy_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        resolved_settings.ensure_directories()
        store = TaskStore(resolved_settings.db_path)
        admin = AdminStore(resolved_settings.db_path, resolved_settings.request_log_max_entries)
        admin.open()
        admin.seed_defaults(resolved_settings)
        admin.migrate_instances()
        admin.migrate_guides()
        # The control plane is the source of truth for ComfyUI connections.
        # Keep the environment-based client only as a compatibility fallback
        # for an empty/new database; managed deployments must not require a
        # duplicate COMFYUI_BASE_URL in .env just for readiness checks.
        managed_instance = next(
            (item for item in admin.list_comfyui_instances() if item.get("enabled")),
            None,
        )
        if managed_instance:
            instance = admin.get_with_secrets("comfyui_instances", managed_instance["id"])
            comfy = ComfyUIClient(
                resolved_settings,
                transport=comfy_transport,
                base_url=instance["base_url"],
                bearer_token=instance.get("comfyui_token", ""),
                auth_mode=instance.get("auth_mode", "bearer"),
                auth_username=instance.get("auth_username", "comfyui"),
                proxy_url=instance.get("proxy_url", ""),
                tls_verify=bool(instance.get("tls_verify", True)),
            )
        else:
            comfy = ComfyUIClient(resolved_settings, transport=comfy_transport)
        manager = TaskManager(resolved_settings, store, comfy, admin=admin)
        await manager.start()
        app.state.settings = resolved_settings
        app.state.auth = AuthService(resolved_settings)
        app.state.manager = manager
        app.state.thumbnail_slots = asyncio.Semaphore(2)
        app.state.admin = admin
        try:
            yield
        finally:
            await manager.stop()
            admin.close()

    return build_api(resolved_settings, lifespan, mcp_router)


app = create_app()

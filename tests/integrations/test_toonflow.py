from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import httpx

from comfyui2api.main import create_app
from tests.support.fakes.comfyui import MockComfy
from tests.support.settings import make_settings


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_should_include_documented_operations_when_exporting_provider(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            settings = make_settings(Path(raw))
            app = create_app(settings, comfy_transport=httpx.MockTransport(MockComfy()))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://gateway"
                ) as client:
                    openapi = await client.get("/openapi.json")
                    self.assertEqual(openapi.status_code, 200)
                    self.assertEqual(
                        openapi.json()["info"]["title"], "Media Gateway Test"
                    )
                    docs = await client.get("/docs")
                    self.assertEqual(docs.status_code, 200)
                    self.assertIn("swagger-ui", docs.text)
                    exported = await client.get("/admin/export/toonflow.ts")
                    self.assertEqual(exported.status_code, 200)
                    self.assertIn("mediaGateway", exported.text)
                    self.assertIn(
                        "attachment",
                        exported.headers.get("content-disposition", "").lower(),
                    )

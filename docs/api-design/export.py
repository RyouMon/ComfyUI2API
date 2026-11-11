"""Export the review-only contract without installing or booting the gateway."""
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "src"))
from comfyui2api_contract.api import DOCS, app, export_openapi

export_openapi(DOCS / "openapi.json")
print(f"Exported {len(app.openapi()['paths'])} paths to {DOCS / 'openapi.json'}")

from pathlib import Path

from comfyui2api.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "workflow" / "API模板.json"


def make_settings(tmp: Path) -> Settings:
    data = tmp / "data"
    return Settings(
        service_name="Media Gateway Test",
        gateway_token="",
        comfyui_base_url="http://mock-comfy",
        comfyui_bearer_token="",
        data_dir=data,
        db_path=data / "tasks.sqlite3",
        workflow_template_path=TEMPLATE,
        comfyui_timeout_seconds=10.0,
        task_timeout_seconds=30.0,
        poll_seconds=0.5,
        worker_count=1,
        output_node_id="7",
        default_model="minimax-h3-easy-unified-v1",
        default_acceleration="h3-larry6",
        max_media_bytes=8 * 1024 * 1024,
        localai_base_url="http://mock-localai/v1",
        localai_api_key="",
        localai_model="mock-local-model",
        spark_base_url="http://mock-spark/v1",
        spark_api_key="",
        spark_model="mock-spark-model",
        frontend_dir=tmp / "frontend",
    )

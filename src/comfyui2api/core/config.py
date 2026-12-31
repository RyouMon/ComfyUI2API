from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .resources import default_template, project_root


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or not value.strip() else value.strip()


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = _env(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"环境变量 {name} 必须是整数") from exc
    if not minimum <= value <= maximum:
        raise RuntimeError(f"环境变量 {name} 必须在 {minimum} 到 {maximum} 之间")
    return value


def _float_env(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = _env(name, str(default))
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"环境变量 {name} 必须是数字") from exc
    if not minimum <= value <= maximum:
        raise RuntimeError(f"环境变量 {name} 必须在 {minimum} 到 {maximum} 之间")
    return value


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"环境变量 {name} 必须是 true/false")


@dataclass(frozen=True)
class Settings:
    service_name: str
    gateway_token: str
    comfyui_base_url: str
    comfyui_bearer_token: str
    data_dir: Path
    db_path: Path
    workflow_template_path: Path
    comfyui_timeout_seconds: float
    task_timeout_seconds: float
    poll_seconds: float
    worker_count: int
    output_node_id: str
    default_model: str
    default_acceleration: str
    max_media_bytes: int
    localai_base_url: str
    localai_api_key: str
    localai_model: str
    spark_base_url: str
    spark_api_key: str
    spark_model: str
    frontend_dir: Path
    event_poll_seconds: float = 1.0
    disconnect_cancel_grace_seconds: float = 3.0

    media_vision_provider_id: str = "local-huihui-qwen38-q6"
    media_asr_provider_id: str = "local-huihui-qwen38-q6"
    media_asr_model: str = "Qwen/Qwen3-ASR-0.6B"
    media_video_interval_seconds: float = 2.0
    media_max_duration_seconds: float = 300.0

    # Browser authentication is deliberately single-user: the password starts
    # from deployment secrets and can be updated from the settings page, while
    # API clients use a stable API key from AUTH_API_KEY (or GATEWAY_TOKEN).
    auth_password: str = ""
    auth_password_hash: str = ""
    auth_secret: str = ""
    auth_api_key: str = ""
    # Compatibility alias for deployments that used the earlier name.
    auth_api_token: str = ""
    auth_session_ttl_seconds: int = 86400
    auth_cookie_name: str = "comfyui2api_session"
    auth_cookie_secure: bool = False
    request_log_max_entries: int = 1000
    seed_comfyui_models: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        root = project_root()
        data_dir = Path(_env("DATA_DIR", str(root / "data")))
        db_path = Path(_env("DATABASE_PATH", str(data_dir / "tasks.sqlite3")))
        template_path = Path(
            _env("WORKFLOW_TEMPLATE_PATH", str(default_template()))
        )
        return cls(
            media_vision_provider_id=_env("MEDIA_VISION_PROVIDER_ID", "local-huihui-qwen38-q6"),
            media_asr_provider_id=_env("MEDIA_ASR_PROVIDER_ID", "local-huihui-qwen38-q6"),
            media_asr_model=_env("MEDIA_ASR_MODEL", "Qwen/Qwen3-ASR-0.6B"),
            media_video_interval_seconds=_float_env("MEDIA_VIDEO_INTERVAL_SECONDS", 2.0, 0.1, 10.0),
            media_max_duration_seconds=_float_env("MEDIA_MAX_DURATION_SECONDS", 300.0, 1.0, 3600.0),
            seed_comfyui_models=_bool_env("SEED_COMFYUI_MODELS", True),
            service_name=_env("SERVICE_NAME", "ComfyUI2API"),
            gateway_token=os.getenv("GATEWAY_TOKEN", "").strip(),
            comfyui_base_url=_env("COMFYUI_BASE_URL", "http://127.0.0.1:18888").rstrip("/"),
            comfyui_bearer_token=os.getenv("COMFYUI_BEARER_TOKEN", "").strip(),
            data_dir=data_dir,
            db_path=db_path,
            workflow_template_path=template_path,
            comfyui_timeout_seconds=_float_env("COMFYUI_TIMEOUT_SECONDS", 180.0, 5.0, 3600.0),
            task_timeout_seconds=_float_env("TASK_TIMEOUT_SECONDS", 86400.0, 30.0, 604800.0),
            poll_seconds=_float_env("POLL_SECONDS", 5.0, 0.5, 60.0),
            worker_count=_int_env("WORKER_COUNT", 1, 1, 8),
            output_node_id=_env("H3_OUTPUT_NODE_ID", "7"),
            default_model=_env("DEFAULT_MODEL", "minimaxh3"),
            default_acceleration=_env("DEFAULT_ACCELERATION", "h3-larry6"),
            max_media_bytes=_int_env("MAX_MEDIA_BYTES", 536870912, 1048576, 2147483648),
            localai_base_url=_env("LOCALAI_BASE_URL", "http://host.docker.internal:14000/v1").rstrip("/"),
            localai_api_key=os.getenv("LOCALAI_API_KEY", "").strip(),
            localai_model=_env(
                "LOCALAI_CONTEXT_IR_MODEL",
                "huihui-ai/Huihui-Qwen3.8-27B-abliterated-UD-Q6_K_XL",
            ),
            spark_base_url=_env("SPARK_API_BASE_URL", "https://api.xhkj.ren/v1").rstrip("/"),
            spark_api_key=os.getenv("SPARK_API_KEY", "").strip(),
            spark_model=_env("SPARK_API_MODEL", "deepseek-flash"),
            frontend_dir=Path(_env("FRONTEND_DIR", str(root / "frontend" / "dist"))),
            event_poll_seconds=_float_env("EVENT_POLL_SECONDS", 1.0, 0.1, 30.0),
            disconnect_cancel_grace_seconds=_float_env(
                "DISCONNECT_CANCEL_GRACE_SECONDS",
                3.0,
                0.0,
                60.0,
            ),
            auth_password=os.getenv("AUTH_PASSWORD", "").strip(),
            auth_password_hash=os.getenv("AUTH_PASSWORD_HASH", "").strip(),
            auth_secret=os.getenv("AUTH_SECRET", "").strip(),
            auth_api_key=os.getenv("AUTH_API_KEY", "").strip(),
            auth_api_token=os.getenv("AUTH_API_TOKEN", "").strip(),
            auth_session_ttl_seconds=_int_env("AUTH_SESSION_TTL_SECONDS", 86400, 300, 2592000),
            auth_cookie_name=_env("AUTH_COOKIE_NAME", "comfyui2api_session"),
            auth_cookie_secure=_bool_env("AUTH_COOKIE_SECURE", False),
            request_log_max_entries=_int_env("REQUEST_LOG_MAX_ENTRIES", 1000, 1, 100000),
        )

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "videos").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "tasks").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "logs").mkdir(parents=True, exist_ok=True)

    def video_path(self, task_id: str) -> Path:
        return self.data_dir / "videos" / f"{task_id}.mp4"

    def task_dir(self, task_id: str) -> Path:
        path = self.data_dir / "tasks" / task_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def gateway_auth_enabled(self) -> bool:
        return bool(self.gateway_token or self.auth_api_key or self.auth_api_token or self.auth_password or self.auth_password_hash)

    @property
    def single_password_auth_enabled(self) -> bool:
        return bool(self.auth_password or self.auth_password_hash)

    @property
    def comfyui_auth_enabled(self) -> bool:
        return bool(self.comfyui_bearer_token)

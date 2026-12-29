from __future__ import annotations

import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .audit import task_outputs
from .capabilities import model_capabilities, validate_generation_config
from .config import Settings
from .core.clock import utc_now
from .core.providers import provider_ids
from .official_skills import DEFAULT_SYSTEM, SKILL_ID, public_source, read_official
from .official_skills import skill_bundle as skill_bundle
from .persistence import instances
from .persistence.bindings import default_input_bindings
from .persistence.configurations import CONFIG_TABLES, write_configuration
from .persistence.content import guide_fields
from .persistence.json_fields import decode_json as _decode_json
from .persistence.json_fields import encode_json as _json
from .persistence.llm_providers import provider_fields, provider_key, provider_models
from .persistence.provider_references import sync_provider_references
from .persistence.video_models import video_model_fields
from .persistence.workflows import (
    legacy_workflow,
    materialise_workflow,
    normalise_workflows,
    public_workflows,
    read_api_graph,
)


def _default_workflow(settings: Settings) -> dict[str, Any]:
    graph = read_api_graph(settings.workflow_template_path)
    item: dict[str, Any] = {
        'id': 'default',
        'name': '默认工作流',
        'path': str(settings.workflow_template_path),
        'comfyui_url': settings.comfyui_base_url,
        'comfyui_token': settings.comfyui_bearer_token,
        'output_node_id': settings.output_node_id,
        'enabled': True,
    }
    if graph is not None:
        item['api_json'] = _json(graph)
        item['input_bindings'] = default_input_bindings(graph)
    return item


class AdminStore:
    """Small SQLite-backed control plane for providers, profiles, prompts and audit logs."""

    # Request details are useful for troubleshooting, but retaining an
    # unbounded audit table turns every generation into permanent database
    # growth. Keep the newest entries; task/output files remain available from
    # their task directories independently of this index.
    DEFAULT_REQUEST_LOG_MAX_ENTRIES = 1000

    def __init__(self, path: Path, request_log_max_entries: int = DEFAULT_REQUEST_LOG_MAX_ENTRIES):
        self.path = path
        self._connection: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self.request_log_max_entries = max(1, int(request_log_max_entries))

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("AdminStore 尚未打开")
        return self._connection

    @staticmethod
    def _prune_request_logs(connection: sqlite3.Connection, maximum: int) -> None:
        connection.execute(
            """
            DELETE FROM request_logs
            WHERE deleted = 0 AND rowid IN (
                SELECT rowid FROM request_logs
                WHERE deleted = 0
                ORDER BY created_at DESC, rowid DESC
                LIMIT -1 OFFSET ?
            )
            """,
            (max(1, int(maximum)),),
        )

    def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS admin_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS comfyui_instances (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, base_url TEXT NOT NULL,
                comfyui_token TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
                description TEXT NOT NULL DEFAULT '', auth_mode TEXT NOT NULL DEFAULT 'bearer',
                auth_username TEXT NOT NULL DEFAULT 'comfyui', proxy_url TEXT NOT NULL DEFAULT '',
                tls_verify INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS model_guides (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                system_prompt TEXT NOT NULL DEFAULT '', skills_json TEXT NOT NULL DEFAULT '[]',
                enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS llm_providers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'openai_compatible',
                base_url TEXT NOT NULL,
                chat_path TEXT NOT NULL DEFAULT '/chat/completions',
                api_key TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS video_models (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                workflow_path TEXT NOT NULL,
                workflows_json TEXT NOT NULL DEFAULT '[]',
                comfyui_url TEXT NOT NULL,
                comfyui_token TEXT NOT NULL DEFAULT '',
                output_node_id TEXT NOT NULL DEFAULT '7',
                context_ir_enabled INTEGER NOT NULL DEFAULT 0,
                ir_provider_id TEXT,
                system_prompt_id TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS prompt_skills (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS system_prompts (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                content TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS request_logs (
                id TEXT PRIMARY KEY,
                task_id TEXT,
                model_id TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'direct',
                input_json TEXT NOT NULL,
                normalized_json TEXT NOT NULL DEFAULT '{}',
                ir_json TEXT,
                output_json TEXT,
                status TEXT NOT NULL DEFAULT 'accepted',
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_request_logs_created_at ON request_logs(created_at DESC);
            CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '新会话',
                status TEXT NOT NULL DEFAULT 'regular',
                message_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_chat_sessions_updated_at ON chat_sessions(updated_at DESC);
            CREATE TABLE IF NOT EXISTS chat_messages (
                session_id TEXT NOT NULL,
                id TEXT NOT NULL,
                role TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                message_json TEXT NOT NULL,
                PRIMARY KEY (session_id, id),
                FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, created_at, id);
            CREATE TABLE IF NOT EXISTS media_understanding_cache (
                cache_key TEXT PRIMARY KEY,
                sha256 TEXT NOT NULL,
                kind TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                model TEXT NOT NULL,
                version TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_used_at TEXT NOT NULL,
                hit_count INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_media_understanding_cache_last_used
                ON media_understanding_cache(last_used_at DESC);
            """
        )
        request_columns = {str(row["name"]) for row in connection.execute("PRAGMA table_info(request_logs)").fetchall()}
        if "deleted" not in request_columns:
            connection.execute("ALTER TABLE request_logs ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0")
        columns = {str(row["name"]) for row in connection.execute("PRAGMA table_info(video_models)").fetchall()}
        if "comfyui_instance_id" not in columns:
            connection.execute("ALTER TABLE video_models ADD COLUMN comfyui_instance_id TEXT")
        if "ir_provider_ids_json" not in columns:
            connection.execute("ALTER TABLE video_models ADD COLUMN ir_provider_ids_json TEXT NOT NULL DEFAULT '[]'")
            connection.execute("UPDATE video_models SET ir_provider_ids_json=json_array(ir_provider_id) WHERE ir_provider_id IS NOT NULL AND ir_provider_id != ''")
        if "workflows_json" not in columns:
            connection.execute("ALTER TABLE video_models ADD COLUMN workflows_json TEXT NOT NULL DEFAULT '[]'")
            legacy_rows = connection.execute("SELECT * FROM video_models").fetchall()
            for legacy_row in legacy_rows:
                legacy = dict(legacy_row)
                workflows = normalise_workflows(None, legacy=legacy)
                connection.execute(
                    "UPDATE video_models SET workflows_json = ? WHERE id = ?",
                    (_json(workflows), legacy["id"]),
                )
        else:
            # Some early development databases already have the column but contain
            # the empty default. Repair those rows with the same Python path.
            legacy_rows = connection.execute(
                "SELECT * FROM video_models WHERE workflows_json IS NULL OR workflows_json = '' OR workflows_json = '[]'"
            ).fetchall()
            for legacy_row in legacy_rows:
                legacy = dict(legacy_row)
                connection.execute(
                    "UPDATE video_models SET workflows_json = ? WHERE id = ?",
                    (_json(normalise_workflows(None, legacy=legacy)), legacy["id"]),
                )
        instance_columns = {str(row["name"]) for row in connection.execute("PRAGMA table_info(comfyui_instances)").fetchall()}
        for name, definition in (
            ("auth_mode", "TEXT NOT NULL DEFAULT 'bearer'"),
            ("auth_username", "TEXT NOT NULL DEFAULT 'comfyui'"),
            ("proxy_url", "TEXT NOT NULL DEFAULT ''"),
            ("tls_verify", "INTEGER NOT NULL DEFAULT 1"),
        ):
            if name not in instance_columns:
                connection.execute(f"ALTER TABLE comfyui_instances ADD COLUMN {name} {definition}")
        self._prune_request_logs(connection, self.request_log_max_entries)
        connection.commit()
        self._connection = connection

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def seed_defaults(self, settings: Settings) -> None:
        now = utc_now()
        default_workflow_json = _json([_default_workflow(settings)])
        with self._lock:
            seeded = self.connection.execute(
                "SELECT value FROM admin_meta WHERE key = 'llm_providers_seeded'"
            ).fetchone()
            rows = self.connection.execute("SELECT COUNT(*) AS n FROM llm_providers").fetchone()
            provider_count = int(rows["n"]) if rows else 0
            if seeded is None and provider_count == 0:
                default_local_models = [
                    {"model": settings.localai_model, "name": settings.localai_model},
                    {
                        "model": "huihui-ai/Huihui-Qwen3.8-27B-abliterated_UD_Q8_K_XL_Vision",
                        "name": "Huihui Qwen3.8 27B Vision",
                    },
                ]
                self.connection.executemany(
                    """
                    INSERT INTO llm_providers (id,name,kind,base_url,chat_path,api_key,model,enabled,config_json,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    [
                        (
                            "local-huihui-qwen38-q6",
                            "本地 LocalAI",
                            "local",
                            settings.localai_base_url,
                            "/chat/completions",
                            settings.localai_api_key,
                            settings.localai_model,
                            1,
                            _json({"source": "LocalAI", "role": "context-ir", "models": default_local_models}),
                            now,
                            now,
                        ),
                        (
                            "spark-deepseek",
                            "讯飞星火 DeepSeek",
                            "spark",
                            settings.spark_base_url,
                            "/chat/completions",
                            settings.spark_api_key,
                            settings.spark_model,
                            1 if settings.spark_api_key else 0,
                            _json({"source": "Spark", "role": "context-ir"}),
                            now,
                            now,
                        ),
                    ],
                )
            if seeded is None:
                self.connection.execute(
                    "INSERT OR REPLACE INTO admin_meta (key, value, updated_at) VALUES ('llm_providers_seeded', '1', ?)",
                    (now,),
                )
            # One-time migration for databases created before the explicit local
            # provider kind was introduced; never overwrite later user edits.
            kind_migrated = self.connection.execute(
                "SELECT value FROM admin_meta WHERE key = 'llm_provider_kind_migrated'"
            ).fetchone()
            if kind_migrated is None:
                self.connection.execute(
                    "UPDATE llm_providers SET kind = 'local' WHERE id = ? AND kind != 'local'",
                    ("local-huihui-qwen38-q6",),
                )
                self.connection.execute(
                    "INSERT OR REPLACE INTO admin_meta (key, value, updated_at) VALUES ('llm_provider_kind_migrated', '1', ?)",
                    (now,),
                )
            skill = self.connection.execute("SELECT id FROM prompt_skills WHERE slug = 'h3-context-ir'").fetchone()
            if skill is None:
                self.connection.execute(
                    """
                    INSERT INTO prompt_skills (id,slug,name,description,content,enabled,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?)
                    """,
                    (
                        "skill-h3-context-ir",
                        "h3-context-ir",
                        "MiniMax H3 Context IR",
                        "把大白话意图、参考素材和镜头要求编排成可执行的 H3 提示词。",
                        """你是 MiniMax H3 的 Context IR 编排器。把用户意图转换成可执行的视频提示词。\n\n规则：\n1. 保留用户的主体、动作、场景、时间、风格和情绪，不擅自改变创作目标。\n2. 如果存在参考素材，必须使用 <Picture N>、<Video N>、<Audio N> 标记，并且 N 只能来自输入素材清单。\n3. 输出应明确主体连续性、动作节奏、镜头运动、景别、光线、色彩、环境和音频；避免无关解释。\n4. 首尾帧素材必须尊重 firstFrame/lastFrame 语义，不能把它们当成普通参考图。\n5. 最终只返回 JSON：prompt、references、notes。references 是按执行顺序排列的素材引用。""",
                        1,
                        now,
                        now,
                    ),
                )
            official = self.connection.execute("SELECT id FROM prompt_skills WHERE id = ?", (SKILL_ID,)).fetchone()
            if official is None:
                self.connection.execute(
                    "INSERT INTO prompt_skills (id,slug,name,description,content,enabled,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (SKILL_ID, "minimax-official-h3-prompt-writing", "MiniMax 官方 · H3 Prompt Writing",
                     "MiniMax-AI/MiniMax-H3 官方原文，附基础模式和全能参考指南，按生成模式加载。",
                     read_official("SKILL.md"), 1, now, now))
                self.connection.execute(
                    "UPDATE prompt_skills SET enabled=0, name=?, description=?, updated_at=? WHERE id=? AND name=?",
                    ("H3 Context IR · 旧版自研规则", "旧版自研简化模板，已由官方技能替代，保留供查阅。", now,
                     "skill-h3-context-ir", "MiniMax H3 Context IR"))
            self.connection.execute(
                "UPDATE system_prompts SET content=?,updated_at=? WHERE id=? AND content=?",
                (DEFAULT_SYSTEM, now, "system-h3-context-ir",
                 "你负责将自然语言视频意图编排为 MiniMax H3 可执行的六段式提示词。只输出 JSON，不输出 Markdown，不解释过程。"))
            prompt = self.connection.execute("SELECT id FROM system_prompts WHERE name = 'H3 Context IR 默认系统提示词'").fetchone()
            if prompt is None:
                self.connection.execute(
                    """
                    INSERT INTO system_prompts (id,name,content,enabled,created_at,updated_at)
                    VALUES (?,?,?,?,?,?)
                    """,
                    (
                        "system-h3-context-ir",
                        "H3 Context IR 默认系统提示词",
                        DEFAULT_SYSTEM,
                        1,
                        now,
                        now,
                    ),
                )
            # Seed an empty catalog only; users may remove or rename a default model.
            model = self.connection.execute("SELECT id FROM video_models LIMIT 1").fetchone()
            if model is None:
                for values in (
                    (
                        "minimaxh3",
                        "MiniMax H3",
                        "用户直接提交完整 H3 提示词。",
                        str(settings.workflow_template_path),
                        default_workflow_json,
                        settings.comfyui_base_url,
                        settings.comfyui_bearer_token,
                        settings.output_node_id,
                        0,
                        None,
                        "system-h3-context-ir",
                        1,
                        _json({"sampling_profile": settings.default_acceleration}),
                        now,
                        now,
                    ),
                    (
                        "minimaxh3-context-ir",
                        "MiniMax H3 · Context IR（在线）",
                        "用户用自然语言描述目标，由配置的在线 LLM 编排 H3 提示词和参考素材。",
                        str(settings.workflow_template_path),
                        default_workflow_json,
                        settings.comfyui_base_url,
                        settings.comfyui_bearer_token,
                        settings.output_node_id,
                        1,
                        "spark-deepseek",
                        "system-h3-context-ir",
                        1,
                        _json({"sampling_profile": settings.default_acceleration}),
                        now,
                        now,
                    ),
                    (
                        "minimaxh3-local-context-ir",
                        "MiniMax H3 · Context IR（本地）",
                        "用户用自然语言描述目标，由本地 Huihui Qwen3.8 编排 H3 提示词和参考素材。",
                        str(settings.workflow_template_path),
                        default_workflow_json,
                        settings.comfyui_base_url,
                        settings.comfyui_bearer_token,
                        settings.output_node_id,
                        1,
                        "local-huihui-qwen38-q6",
                        "system-h3-context-ir",
                        1,
                        _json({"sampling_profile": settings.default_acceleration}),
                        now,
                        now,
                    ),
                ):
                    self.connection.execute(
                        """
                        INSERT INTO video_models (id,name,description,workflow_path,workflows_json,comfyui_url,comfyui_token,output_node_id,context_ir_enabled,ir_provider_id,system_prompt_id,enabled,config_json,created_at,updated_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        values,
                    )
            self.connection.commit()

    def migrate_instances(self) -> None:
        instances.migrate_instances(self)

    def list_comfyui_instances(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{**item, "models": instances.references(self, item["id"])} for item in self._list("comfyui_instances")]

    def _list(self, table: str, order: str = "updated_at DESC") -> list[dict[str, Any]]:
        with self._lock:
            rows = self.connection.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
        return [self._row(row) for row in rows]

    def list_llm_providers(self) -> list[dict[str, Any]]:
        return self._list("llm_providers")

    def list_video_models(self) -> list[dict[str, Any]]:
        return self._list("video_models")

    def list_skills(self) -> list[dict[str, Any]]:
        skills = self._list("prompt_skills")
        for item in skills:
            if item["id"] == SKILL_ID:
                item["source"] = public_source(item["content"])
        return skills

    def list_system_prompts(self) -> list[dict[str, Any]]:
        return self._list("system_prompts")

    def get(self, table: str, item_id: str) -> dict[str, Any] | None:
        if table not in CONFIG_TABLES:
            raise ValueError("不允许读取此配置表")
        with self._lock:
            row = self.connection.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        return self._row(row) if row else None

    def get_with_secrets(self, table: str, item_id: str) -> dict[str, Any] | None:
        if table not in {"llm_providers", "video_models", "comfyui_instances"}:
            raise ValueError("仅供应商和视频模型支持内部密钥读取")
        with self._lock:
            row = self.connection.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["config_json"] = _decode_json(result.get("config_json"), {})
        if table == "llm_providers":
            result["models"] = provider_models((result["config_json"] or {}).get("models"), result.get("model"))
        if table == "video_models":
            result["ir_provider_ids"] = provider_ids(result)
            result.pop("ir_provider_ids_json", None)
            result["workflows_json"] = [materialise_workflow(item) for item in (_decode_json(result.get("workflows_json"), legacy_workflow(result)) or []) if isinstance(item, dict)]
            result = instances.hydrate_profile(self, result)
        return result

    def get_raw(self, table: str, item_id: str) -> dict[str, Any] | None:
        if table not in CONFIG_TABLES:
            raise ValueError("不允许读取此配置表")
        with self._lock:
            row = self.connection.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None

    def list_guides(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._row(r) for r in self.connection.execute("SELECT * FROM model_guides ORDER BY name").fetchall()]

    def migrate_guides(self) -> None:
        for profile in self.list_video_models():
            config = dict(profile.get("config_json") or {})
            if config.get("guide_id"):
                continue
            prompt_id = profile.get("system_prompt_id")
            prompt = self.get_raw("system_prompts", str(prompt_id)) if prompt_id else None
            guide_id = "minimax-h3" if prompt_id in (None, "system-h3-context-ir") else "legacy-" + str(prompt_id)
            if not self.get("model_guides", guide_id):
                self.upsert("model_guides", {"id": guide_id, "name": guide_id, "description": "从现有视频模型迁移，保留官方 H3 提示词规则", "system_prompt": (prompt or {}).get("content") or DEFAULT_SYSTEM, "skills_json": [s for s in self.list_skills() if s.get("enabled")], "enabled": True})
            config["guide_id"] = guide_id
            with self._lock:
                self.connection.execute("UPDATE video_models SET config_json=? WHERE id=?", (_json(config), profile["id"]))
                self.connection.commit()

    def get_enabled_skill_text(self) -> str:
        skills = [item for item in self.list_skills() if item.get("enabled")]
        return "\n\n".join(f"## Skill: {item['name']}\n{item['content']}" for item in skills)

    def get_skill_bundle(self, request: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        from .guides import bundle
        profile = request.get("ir_model_snapshot") or self.get_with_secrets("video_models", str(request.get("base_model_id", request["model"]))) or {}
        _, text, used = bundle(self, profile, request)
        return text, used

    def create_request_log(self, *, model_id: str, mode: str, input_data: Any, normalized: Any, ir: Any = None) -> str:
        log_id = "req_" + uuid.uuid4().hex
        now = utc_now()
        with self._lock, self.connection:
            self.connection.execute(
                "INSERT INTO request_logs (id,model_id,mode,input_json,normalized_json,ir_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (log_id, model_id, mode, _json(input_data), _json(normalized), _json(ir) if ir is not None else None, now, now),
            )
            self._prune_request_logs(self.connection, self.request_log_max_entries)
        return log_id

    def update_request_log(self, log_id: str, **fields: Any) -> None:
        allowed = {"task_id", "mode", "input_json", "normalized_json", "ir_json", "output_json", "status", "error_message"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"不允许更新日志字段：{sorted(unknown)}")
        fields = dict(fields)
        if "input_json" in fields and not isinstance(fields["input_json"], str):
            fields["input_json"] = _json(fields["input_json"])
        if "normalized_json" in fields and not isinstance(fields["normalized_json"], str):
            fields["normalized_json"] = _json(fields["normalized_json"])
        if "ir_json" in fields and fields["ir_json"] is not None and not isinstance(fields["ir_json"], str):
            fields["ir_json"] = _json(fields["ir_json"])
        if "output_json" in fields and fields["output_json"] is not None and not isinstance(fields["output_json"], str):
            fields["output_json"] = _json(fields["output_json"])
        fields["updated_at"] = utc_now()
        assignment = ", ".join(f"{name} = ?" for name in fields)
        with self._lock, self.connection:
            self.connection.execute(f"UPDATE request_logs SET {assignment} WHERE id = ?", [*fields.values(), log_id])

    @staticmethod
    def _decode_log_json(value: Any, default: Any = None) -> Any:
        return _decode_json(value, default)

    @staticmethod
    def _log_preview(row: sqlite3.Row) -> dict[str, Any] | None:
        if not row["task_status"] or row["task_deleted"]:
            return None
        task_id = row["task_id"]
        outputs = task_outputs(task_id, {
            "object": row["task_object"], "status": row["task_status"],
            "video_path": row["task_video_path"], "output": _decode_json(row["task_output_json"], None),
        })
        if not outputs:
            return None
        first = outputs[0]
        url = None
        if first["type"] in {"image", "video", "audio"}:
            url = f"/v1/tasks/{quote(task_id, safe='')}/outputs/{quote(first['id'], safe='')}?thumbnail=true"
        return {"type": first["type"], "url": url, "count": len(outputs)}

    @staticmethod
    def _log_summary(row: sqlite3.Row) -> dict[str, Any]:
        task_status = row["task_status"]
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "model_id": row["model_id"],
            "mode": row["mode"],
            "status": row["status"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "preview": AdminStore._log_preview(row),
            "task": {
                "status": task_status,
                "progress": row["task_progress"],
                "stage": row["task_stage"],
                "error": {"code": row["task_error_code"], "message": row["task_error_message"]}
                if row["task_error_message"] else None,
            } if task_status else None,
        }

    def list_request_logs(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        """Return a compact list. Large input and IR JSON is loaded only on detail."""
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self.connection.execute(
                """
                SELECT r.id, r.task_id, r.model_id, r.mode, r.status, r.error_message,
                       r.created_at, r.updated_at,
                       t.status AS task_status, t.progress AS task_progress, t.stage AS task_stage,
                       t.object AS task_object, t.output_json AS task_output_json,
                       t.video_path AS task_video_path, t.deleted AS task_deleted,
                       t.error_code AS task_error_code, t.error_message AS task_error_message
                FROM request_logs r LEFT JOIN tasks t ON t.id = r.task_id
                WHERE r.deleted = 0
                ORDER BY r.created_at DESC LIMIT ? OFFSET ?
                """,
                (limit, max(0, offset)),
            ).fetchall()
        return [self._log_summary(row) for row in rows]

    def request_log_exports(self, log_ids: list[str]) -> list[dict[str, Any]]:
        """Return active request records selected for a downloadable archive."""
        if not log_ids:
            return []
        placeholders = ", ".join("?" for _ in log_ids)
        with self._lock:
            rows = self.connection.execute(
                f"""
                SELECT id, task_id, model_id, mode, status, error_message,
                       input_json, normalized_json, ir_json, output_json,
                       created_at, updated_at
                FROM request_logs
                WHERE deleted = 0 AND id IN ({placeholders})
                ORDER BY created_at ASC, rowid ASC
                """,
                log_ids,
            ).fetchall()
        return [
            {
                "id": row["id"],
                "task_id": row["task_id"],
                "model_id": row["model_id"],
                "mode": row["mode"],
                "status": row["status"],
                "error_message": row["error_message"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "input": self._decode_log_json(row["input_json"], {}),
                "normalized": self._decode_log_json(row["normalized_json"], {}),
                "context_ir": self._decode_log_json(row["ir_json"], None),
                "output": self._decode_log_json(row["output_json"], None),
            }
            for row in rows
        ]

    def delete_request_logs(self, log_ids: list[str]) -> list[dict[str, Any]]:
        """Permanently remove selected log rows while retaining task data and files."""
        if not log_ids:
            return []
        placeholders = ", ".join("?" for _ in log_ids)
        with self._lock:
            rows = self.connection.execute(
                f"SELECT id, task_id FROM request_logs WHERE id IN ({placeholders})",
                log_ids,
            ).fetchall()
            if rows:
                self.connection.execute(
                    f"DELETE FROM request_logs WHERE id IN ({placeholders})",
                    log_ids,
                )
                self.connection.commit()
        return [{"id": row["id"], "task_id": row["task_id"]} for row in rows]

    def get_request_log(self, log_id: str) -> dict[str, Any] | None:
        """Return the complete request audit record with its task state."""
        with self._lock:
            row = self.connection.execute(
                """
                SELECT r.*, t.id AS joined_task_id, t.object AS task_object, t.status AS task_status,
                       t.progress AS task_progress, t.model AS task_model, t.prompt AS task_prompt,
                       t.seconds AS task_seconds, t.request_json AS task_request_json,
                       t.created_at AS task_created_at, t.updated_at AS task_updated_at,
                       t.started_at AS task_started_at, t.completed_at AS task_completed_at,
                       t.comfy_prompt_id AS task_comfy_prompt_id, t.output_json AS task_output_json,
                       t.video_path AS task_video_path, t.error_code AS task_error_code,
                       t.error_message AS task_error_message, t.stage AS task_stage,
                       t.cancel_json AS task_cancellation_json
                FROM request_logs r LEFT JOIN tasks t ON t.id = r.task_id
                WHERE r.id = ? AND r.deleted = 0
                """,
                (log_id,),
            ).fetchone()
        if row is None:
            return None
        result = {
            "id": row["id"],
            "task_id": row["task_id"],
            "model_id": row["model_id"],
            "mode": row["mode"],
            "status": row["status"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "input": self._decode_log_json(row["input_json"], {}),
            "normalized": self._decode_log_json(row["normalized_json"], {}),
            "context_ir": self._decode_log_json(row["ir_json"], None),
            "output": self._decode_log_json(row["output_json"], None),
        }
        if row["joined_task_id"]:
            result["task"] = {
                "id": row["joined_task_id"],
                "object": row["task_object"],
                "status": row["task_status"],
                "progress": row["task_progress"],
                "model": row["task_model"],
                "prompt": row["task_prompt"],
                "seconds": row["task_seconds"],
                "request": self._decode_log_json(row["task_request_json"], {}),
                "created_at": row["task_created_at"],
                "updated_at": row["task_updated_at"],
                "started_at": row["task_started_at"],
                "completed_at": row["task_completed_at"],
                "comfy_prompt_id": row["task_comfy_prompt_id"],
                "output": self._decode_log_json(row["task_output_json"], None),
                "video_path": row["task_video_path"],
                "error": {"code": row["task_error_code"], "message": row["task_error_message"]}
                if row["task_error_message"] else None,
                "stage": row["task_stage"],
                "cancellation": self._decode_log_json(row["task_cancellation_json"], None),
            }
        return result

    @staticmethod
    def _chat_thread(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "status": row["status"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "messageIds": _decode_json(row["message_ids_json"], []),
            "deleted": bool(row["deleted"]),
        }

    @staticmethod
    def _chat_message(row: sqlite3.Row) -> dict[str, Any]:
        value = _decode_json(row["message_json"], {})
        if not isinstance(value, dict):
            value = {}
        value.setdefault("id", row["id"])
        value.setdefault("threadId", row["session_id"])
        value.setdefault("role", row["role"])
        value.setdefault("createdAt", row["created_at"])
        return value

    def chat_state(self, settings: Settings) -> dict[str, list[dict[str, Any]]]:
        """Return all active sessions and their messages for the single operator."""
        from .chat import public_chat_message

        with self._lock:
            session_rows = self.connection.execute(
                "SELECT * FROM chat_sessions WHERE deleted = 0 ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            message_rows = self.connection.execute(
                "SELECT * FROM chat_messages ORDER BY created_at ASC, id ASC"
            ).fetchall()
        threads = [self._chat_thread(row) for row in session_rows]
        active = {thread["id"] for thread in threads}
        grouped: dict[str, list[dict[str, Any]]] = {thread_id: [] for thread_id in active}
        for row in message_rows:
            if row["session_id"] in grouped:
                grouped[row["session_id"]].append(
                    public_chat_message(self._chat_message(row), str(row["session_id"]))
                )
        messages = [message for thread in threads for message in grouped[thread["id"]]]
        return {"threads": threads, "messages": messages}

    def _chat_public_message(self, session_id: str, message_id: str, settings: Settings) -> dict[str, Any] | None:
        from .chat import public_chat_message

        row = self.connection.execute(
            "SELECT * FROM chat_messages WHERE session_id = ? AND id = ?",
            (session_id, message_id),
        ).fetchone()
        if row is None:
            return None
        return public_chat_message(self._chat_message(row), session_id)

    def append_chat_pair(
        self,
        session_id: str,
        user: dict[str, Any],
        assistant: dict[str, Any],
        settings: Settings,
    ) -> dict[str, Any]:
        """Atomically append a user/assistant pair, safe for concurrent devices."""
        from .chat import externalize_chat_message, public_chat_message

        session_id = str(session_id).strip()
        if not session_id:
            raise ValueError("会话 ID 不能为空")
        if not isinstance(user, dict) or not isinstance(assistant, dict):
            raise ValueError("会话消息必须是对象")
        user = externalize_chat_message(user, settings, session_id)
        assistant = externalize_chat_message(assistant, settings, session_id)
        if str(user.get("threadId") or session_id) != session_id or str(assistant.get("threadId") or session_id) != session_id:
            raise ValueError("消息所属会话不一致")
        user["threadId"] = assistant["threadId"] = session_id
        user_id, assistant_id = str(user.get("id") or ""), str(assistant.get("id") or "")
        if not user_id or not assistant_id or user_id == assistant_id:
            raise ValueError("会话消息 ID 无效")
        now = utc_now()
        title = " ".join(
            str(part.get("text") or "").strip()
            for part in user.get("content", [])
            if isinstance(part, dict) and part.get("type") == "text"
        ).strip()[:60] or "素材生成"
        with self._lock, self.connection:
            session = self.connection.execute(
                "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if session is not None and session["deleted"]:
                raise ValueError("会话已删除")
            if session is None:
                message_ids = []
                self.connection.execute(
                    "INSERT INTO chat_sessions (id,title,status,message_ids_json,created_at,updated_at,deleted) VALUES (?,?,?,?,?,?,0)",
                    (session_id, title, "regular", "[]", now, now),
                )
            else:
                message_ids = _decode_json(session["message_ids_json"], [])
                if not isinstance(message_ids, list):
                    message_ids = []
            existing_ids = set(str(value) for value in message_ids)
            if user_id in existing_ids or assistant_id in existing_ids:
                current = self._chat_public_message(session_id, assistant_id, settings)
                if current is None:
                    current = self._chat_public_message(session_id, user_id, settings)
                return current or assistant
            for message in (user, assistant):
                message_id = str(message["id"])
                self.connection.execute(
                    "INSERT INTO chat_messages (session_id,id,role,created_at,updated_at,message_json) VALUES (?,?,?,?,?,?)",
                    (
                        session_id,
                        message_id,
                        str(message.get("role") or "assistant"),
                        str(message.get("createdAt") or now),
                        now,
                        _json(message),
                    ),
                )
                message_ids.append(message_id)
            self.connection.execute(
                "UPDATE chat_sessions SET title = CASE WHEN title = '新会话' THEN ? ELSE title END, message_ids_json = ?, updated_at = ? WHERE id = ?",
                (title, _json(message_ids), now, session_id),
            )
        return public_chat_message(assistant, session_id)

    def update_chat_message(
        self,
        session_id: str,
        message_id: str,
        message: dict[str, Any],
        settings: Settings,
    ) -> dict[str, Any] | None:
        from .chat import externalize_chat_message, merge_chat_message, public_chat_message, restore_chat_media_references

        if not isinstance(message, dict):
            raise ValueError("会话消息必须是对象")
        with self._lock, self.connection:
            # Reserve the writer before reading, including for other processes
            # whose AdminStore instances do not share this Python lock.
            self.connection.execute("BEGIN IMMEDIATE")
            current_row = self.connection.execute(
                "SELECT m.* FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id "
                "WHERE m.session_id = ? AND m.id = ? AND s.deleted = 0",
                (session_id, message_id),
            ).fetchone()
            if current_row is None:
                return None
            current = self._chat_message(current_row)
            candidate = merge_chat_message(current, message)
            if candidate == current:
                return public_chat_message(current, session_id)
            candidate = {**candidate, "threadId": session_id, "id": message_id}
            message = restore_chat_media_references(candidate, current, session_id)
            message = externalize_chat_message(message, settings, session_id)
            now = utc_now()
            self.connection.execute(
                "UPDATE chat_messages SET role = ?, updated_at = ?, message_json = ? WHERE session_id = ? AND id = ?",
                (str(message.get("role") or "assistant"), now, _json(message), session_id, message_id),
            )
            self.connection.execute(
                "UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (now, session_id)
            )
        return public_chat_message(message, session_id)

    def update_chat_thread(self, session_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "status", "deleted"}
        unknown = set(patch) - allowed
        if unknown:
            raise ValueError(f"不允许更新会话字段：{sorted(unknown)}")
        values = {key: patch[key] for key in allowed if key in patch}
        if "title" in values:
            values["title"] = str(values["title"]).strip()[:120] or "新会话"
        if "status" in values and values["status"] not in {"regular", "archived"}:
            raise ValueError("会话状态无效")
        if "deleted" in values:
            values["deleted"] = int(bool(values["deleted"]))
        if not values:
            values["updated_at"] = utc_now()
        else:
            values["updated_at"] = utc_now()
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._lock, self.connection:
            cursor = self.connection.execute(
                f"UPDATE chat_sessions SET {assignments} WHERE id = ?",
                [*values.values(), session_id],
            )
            if cursor.rowcount != 1:
                return None
            row = self.connection.execute(
                "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return self._chat_thread(row) if row else None

    def chat_media_path(self, session_id: str, message_id: str, artifact: str, settings: Settings) -> Path | None:
        from .chat import chat_media_path

        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM chat_messages WHERE session_id = ? AND id = ?",
                (session_id, message_id),
            ).fetchone()
        if row is None:
            return None
        return chat_media_path(self._chat_message(row), settings, session_id, message_id, artifact)

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {
                "comfyui_instances": int(self.connection.execute("SELECT COUNT(*) FROM comfyui_instances").fetchone()[0]),
                "llm_providers": int(self.connection.execute("SELECT COUNT(*) FROM llm_providers").fetchone()[0]),
                "video_models": int(self.connection.execute("SELECT COUNT(*) FROM video_models").fetchone()[0]),
                "skills": int(self.connection.execute("SELECT COUNT(*) FROM prompt_skills").fetchone()[0]),
                "system_prompts": int(self.connection.execute("SELECT COUNT(*) FROM system_prompts").fetchone()[0]),
                "requests": int(self.connection.execute("SELECT COUNT(*) FROM request_logs WHERE deleted = 0").fetchone()[0]),
            }

    def upsert(self, table: str, payload: dict[str, Any], item_id: str | None = None) -> dict[str, Any]:
        if table not in CONFIG_TABLES:
            raise ValueError("不支持的配置类型")
        now = utc_now()
        payload_id = str(payload.get("id") or "").strip()
        key = str(item_id).strip() if item_id else payload_id or f"{table.rstrip('s')}-{uuid.uuid4().hex[:12]}"
        with self._lock, self.connection:
            existing = self.get_raw(table, key)
            result_key = key
            if table == "llm_providers":
                result_key = provider_key(self.connection, key, payload_id if existing and item_id else "")

            # Binding legacy workflows can itself insert instances. Keep it in this transaction.
            fields = self._configuration_fields(table, key, payload, existing or {})
            write_configuration(
                self.connection, table, key, fields,
                exists=existing is not None, result_key=result_key, now=now,
            )
            if result_key != key:
                sync_provider_references(self.connection, key, result_key, now)
        return self.get(table, result_key) or {}

    def _configuration_fields(
        self, table: str, key: str, payload: dict[str, Any], existing: dict[str, Any],
    ) -> dict[str, Any]:
        if table == "comfyui_instances":
            return instances.instance_fields(payload, existing)
        if table == "llm_providers":
            return provider_fields(payload, existing)
        if table == "video_models":
            return video_model_fields(self, key, payload, existing, validate_generation_config)
        if table == "model_guides":
            from .skill_packages import normalise

            return guide_fields(payload, existing, normalise)
        return payload

    def delete(self, table: str, item_id: str) -> bool:
        if table not in CONFIG_TABLES:
            raise ValueError("不支持的配置类型")
        with self._lock, self.connection:
            if table == "comfyui_instances":
                used = instances.references(self, item_id)
                if used:
                    raise ValueError("实例仍被生成模型引用，请先切换实例：" + "、".join(m["name"] for m in used))
            if table == "model_guides" and self.connection.execute("SELECT 1 FROM video_models WHERE json_extract(config_json, '$.guide_id')=?", (item_id,)).fetchone():
                raise ValueError("此指南仍被生成模型引用，请先更换模型指南")
            cursor = self.connection.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))
            if table == "llm_providers" and cursor.rowcount == 1:
                sync_provider_references(self.connection, item_id, None, utc_now())
            self.connection.commit()
        return cursor.rowcount == 1

    def get_media_understanding_cache(self, cache_key: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM media_understanding_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            payload = _decode_json(row["payload_json"], None)
            if not isinstance(payload, dict):
                return None
            self.connection.execute(
                "UPDATE media_understanding_cache SET last_used_at = ?, hit_count = hit_count + 1 WHERE cache_key = ?",
                (now, cache_key),
            )
            self.connection.commit()
            return {
                "cache_key": str(row["cache_key"]),
                "sha256": str(row["sha256"]),
                "kind": str(row["kind"]),
                "provider_id": str(row["provider_id"]),
                "model": str(row["model"]),
                "version": str(row["version"]),
                "payload": payload,
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
                "hit_count": int(row["hit_count"]) + 1,
            }

    def put_media_understanding_cache(
        self,
        cache_key: str,
        *,
        sha256: str,
        kind: str,
        provider_id: str,
        model: str,
        version: str,
        payload: dict[str, Any],
        max_entries: int = 2000,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            existing = self.connection.execute(
                "SELECT created_at FROM media_understanding_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            created_at = str(existing["created_at"]) if existing else now
            self.connection.execute(
                """
                INSERT OR REPLACE INTO media_understanding_cache (
                    cache_key, sha256, kind, provider_id, model, version,
                    payload_json, created_at, updated_at, last_used_at, hit_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    cache_key,
                    sha256,
                    kind,
                    provider_id,
                    model,
                    version,
                    _json(payload),
                    created_at,
                    now,
                    now,
                ),
            )
            self.connection.execute(
                """
                DELETE FROM media_understanding_cache
                WHERE rowid IN (
                    SELECT rowid FROM media_understanding_cache
                    ORDER BY last_used_at DESC, rowid DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (max(1, int(max_entries)),),
            )
            self.connection.commit()
        return {"cache_key": cache_key, "cached_at": now}

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        result["config_json"] = _decode_json(result.get("config_json"), {})
        if "model" in result:
            result["models"] = provider_models((result["config_json"] or {}).get("models"), result.get("model"))
        if "skills_json" in result:
            from .skill_packages import materialize
            result["skills_json"] = [materialize(s) for s in _decode_json(result["skills_json"], [])]
        if "workflows_json" in result:
            result["ir_provider_ids"] = provider_ids(result)
            result.pop("ir_provider_ids_json", None)
            workflows = _decode_json(result.get("workflows_json"), legacy_workflow(result))
            result["workflows_json"] = public_workflows(workflows)
            result["workflows"] = result["workflows_json"]
            result["capabilities"] = model_capabilities(result)
        for key in ("enabled", "context_ir_enabled", "tls_verify"):
            if key in result:
                result[key] = bool(result[key])
        if "api_key" in result:
            result["api_key_configured"] = bool(result.pop("api_key"))
        if "comfyui_token" in result:
            result["comfyui_token_configured"] = bool(result.pop("comfyui_token"))
        if "workflows_json" in result and result.get("comfyui_instance_id"):
            result.pop("comfyui_url", None)
            result.pop("comfyui_token_configured", None)
        return result



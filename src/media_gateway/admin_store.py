from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .audit import task_outputs
from .config import Settings
from .official_skills import SKILL_ID, DEFAULT_SYSTEM, read_official, public_source, skill_bundle
from .capabilities import model_capabilities, validate_generation_config


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode_json(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if not value:
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _positive_integer(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if isinstance(value, float) and value != number:
        return None
    return number if number > 0 else None


def _provider_models(value: Any, fallback: Any = "", *, strict: bool = False) -> list[dict[str, Any]]:
    """Normalize the provider model directory while retaining old rows."""
    items = _decode_json(value, value if isinstance(value, list) else [])
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(items, list):
        for item in items:
            if isinstance(item, str):
                model = item.strip()
                name = model
            elif isinstance(item, dict):
                model = str(item.get("model") or item.get("id") or "").strip()
                name = str(item.get("name") or model).strip() or model
            else:
                continue
            max_tokens = _positive_integer(item.get("max_tokens")) if isinstance(item, dict) else None
            context_length = _positive_integer(item.get("context_length")) if isinstance(item, dict) else None
            if strict and isinstance(item, dict):
                if item.get("max_tokens") not in (None, "") and max_tokens is None:
                    raise ValueError(f"模型 {model or '未命名'} 的输出额度必须是正整数")
                if item.get("context_length") not in (None, "") and context_length is None:
                    raise ValueError(f"模型 {model or '未命名'} 的上下文长度必须是正整数")
            if model and model not in seen:
                normalized = {"model": model, "name": name}
                if max_tokens is not None:
                    normalized["max_tokens"] = max_tokens
                if context_length is not None:
                    normalized["context_length"] = context_length
                result.append(normalized)
                seen.add(model)
    if not result:
        model = str(fallback or "").strip()
        if model:
            result.append({"model": model, "name": model})
    return result


def _read_api_graph(path: Any) -> dict[str, Any] | None:
    raw_path = str(path or '').strip()
    if not raw_path:
        return None
    candidate = Path(raw_path)
    if not candidate.is_file():
        return None
    try:
        payload = json.loads(candidate.read_text(encoding='utf-8'))
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _canonical_api_json(value: Any) -> tuple[str, dict[str, Any] | None]:
    if value is None or value == '':
        return '', None
    payload = _decode_json(value, None)
    if not isinstance(payload, dict) or not payload:
        raise ValueError('ComfyUI API JSON 必须是非空对象')
    for node_id, node in payload.items():
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError('ComfyUI API JSON 的节点 ID 必须是非空字符串')
        if not isinstance(node, dict) or not isinstance(node.get('class_type'), str) or not node.get('class_type').strip():
            raise ValueError(f'节点 {node_id} 必须包含 class_type')
        if not isinstance(node.get('inputs'), dict):
            raise ValueError(f'节点 {node_id} 必须包含 inputs 对象')
    return _json(payload), payload


def _default_input_bindings(graph: dict[str, Any]) -> list[dict[str, str]]:
    annotated: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    for node_id, node in graph.items():
        if not isinstance(node, dict) or not isinstance(node.get('inputs'), dict):
            continue
        meta = node.get('_meta')
        annotations = meta.get('comfyui2api') if isinstance(meta, dict) else None
        if not isinstance(annotations, dict):
            continue
        for field, key in annotations.items():
            key_name = str(key or '').strip()
            if key_name and field in node['inputs'] and key_name not in seen_keys:
                seen_keys.add(key_name)
                annotated.append({'key': key_name, 'label': key_name, 'node_id': str(node_id), 'field': str(field)})
    if annotated:
        return annotated
    candidates = [
        ('prompt', '提示词', '8', 'value'),
        ('seed', '随机种子', '60', 'noise_seed'),
        ('media_state', '媒体引用状态', '2', 'media_state'),
        ('mode', '生成模式', '3', 'mode'),
        ('resolution', '分辨率', '3', 'resolution'),
        ('ratio', '画面比例', '3', 'aspect_ratio'),
        ('width', '画面宽度', '3', 'width'),
        ('height', '画面高度', '3', 'height'),
        ('seconds', '时长（秒）', '3', 'seconds'),
        ('keyframe_role', '首尾帧角色', '3', 'keyframe_role'),
        ('ref_image_size', '参考图尺寸', '3', 'ref_image_size'),
        ('filename_prefix', '输出文件前缀', '7', 'filename_prefix'),
    ]
    result: list[dict[str, str]] = []
    for key, label, node_id, field in candidates:
        node = graph.get(node_id)
        if isinstance(node, dict) and isinstance(node.get('inputs'), dict) and field in node['inputs']:
            result.append({'key': key, 'label': label, 'node_id': node_id, 'field': field})
    return result


def _normalise_bindings(value: Any, graph: dict[str, Any], workflow_id: str) -> list[dict[str, str]]:
    if value is None:
        items: Any = _default_input_bindings(graph)
    else:
        items = _decode_json(value, None)
        if not isinstance(items, list):
            raise ValueError(f'工作流 {workflow_id} 的输入绑定必须是数组')
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise ValueError(f'工作流 {workflow_id} 的第 {index + 1} 个输入绑定必须是对象')
        key = str(raw.get('key') or '').strip()
        node_id = str(raw.get('node_id') or raw.get('nodeId') or '').strip()
        field = str(raw.get('field') or '').strip()
        label = str(raw.get('label') or key).strip() or key
        if not key or not node_id or not field:
            raise ValueError(f'工作流 {workflow_id} 的输入绑定必须包含 key、node_id 和 field')
        if key in seen:
            raise ValueError(f'工作流 {workflow_id} 的输入绑定 key 不能重复：{key}')
        node = graph.get(node_id)
        if not isinstance(node, dict) or not isinstance(node.get('inputs'), dict):
            raise ValueError(f'工作流 {workflow_id} 的输入绑定节点不存在：{node_id}')
        if field not in node['inputs']:
            raise ValueError(f'工作流 {workflow_id} 的输入字段不存在：{node_id}.{field}')
        seen.add(key)
        result.append({'key': key, 'label': label, 'node_id': node_id, 'field': field})
    return result


def _guess_output_node_id(graph: dict[str, Any]) -> str:
    for node_id, node in graph.items():
        class_type = str(node.get('class_type') or '').lower() if isinstance(node, dict) else ''
        if 'savevideo' in class_type or ('video' in class_type and 'output' in class_type) or 'output' in class_type:
            return str(node_id)
    return next(iter(graph), '7')


def _materialise_workflow(raw: dict[str, Any]) -> dict[str, Any]:
    item = dict(raw)
    path = str(item.get('path') or item.get('workflow_path') or '').strip()
    api_text = str(item.get('api_json') or '').strip()
    graph: dict[str, Any] | None = None
    if api_text:
        try:
            api_text, graph = _canonical_api_json(api_text)
        except ValueError:
            # Keep a readable admin response even if an old database row has bad JSON.
            graph = None
    elif path:
        graph = _read_api_graph(path)
        if graph is not None:
            api_text = _json(graph)
    item['path'] = path
    item['api_json'] = api_text
    if graph is not None:
        try:
            item['input_bindings'] = _normalise_bindings(item.get('input_bindings'), graph, str(item.get('id') or 'workflow'))
        except ValueError:
            item['input_bindings'] = []
    else:
        item['input_bindings'] = _decode_json(item.get('input_bindings'), [])
    item['api_json_configured'] = bool(api_text)
    return item


def _legacy_workflow(row: dict[str, Any]) -> list[dict[str, Any]]:
    path = str(row.get('workflow_path') or '').strip()
    item = {
        'id': 'default',
        'name': '默认工作流',
        'path': path,
        'comfyui_url': str(row.get('comfyui_url') or ''),
        'comfyui_token': str(row.get('comfyui_token') or ''),
        'output_node_id': str(row.get('output_node_id') or '7'),
        'enabled': True,
    }
    return [_materialise_workflow(item)]


def _normalise_workflows(
    value: Any,
    *,
    legacy: dict[str, Any] | None = None,
    existing: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Validate and canonicalise the workflow list stored for a video model."""
    if value is None:
        items: Any = existing if existing else _legacy_workflow(legacy or {})
    else:
        items = _decode_json(value, None)
    if not isinstance(items, list) or not items:
        raise ValueError('视频模型至少需要配置一个 ComfyUI API JSON 工作流')

    existing_by_id = {
        str(item.get('id')): item
        for item in (existing or [])
        if isinstance(item, dict) and item.get('id')
    }
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise ValueError(f'第 {index + 1} 个工作流配置必须是对象')
        item_id = str(raw.get('id') or f'workflow-{index + 1}').strip()
        if not item_id or item_id in seen:
            raise ValueError('工作流 id 必须非空且唯一')
        seen.add(item_id)
        previous = existing_by_id.get(item_id, {})
        path = str(raw.get('path') or raw.get('workflow_path') or previous.get('path') or previous.get('workflow_path') or '').strip()
        api_value = raw['api_json'] if 'api_json' in raw else previous.get('api_json')
        if api_value in (None, '') and path:
            graph_from_path = _read_api_graph(path)
            api_value = _json(graph_from_path) if graph_from_path is not None else ''
        api_text, graph = _canonical_api_json(api_value)
        if not api_text and not path:
            raise ValueError(f'工作流 {item_id} 缺少 ComfyUI API JSON')
        bindings_value = raw['input_bindings'] if 'input_bindings' in raw else previous.get('input_bindings')
        bindings = _normalise_bindings(bindings_value, graph, item_id) if graph is not None else _decode_json(bindings_value, [])
        token = raw.get('comfyui_token')
        if token is None:
            token = raw.get('token')
        if token is None or not str(token).strip():
            token = previous.get('comfyui_token', '')
        comfyui_url = raw.get('comfyui_url') or raw.get('url') or previous.get('comfyui_url')
        if not comfyui_url and legacy:
            comfyui_url = legacy.get('comfyui_url')
        output_node_id = raw.get('output_node_id') or previous.get('output_node_id')
        if not output_node_id and legacy:
            output_node_id = legacy.get('output_node_id')
        output_node_id = str(output_node_id or '').strip()
        output_explicit = 'output_node_id' in raw or 'output_node_id' in previous
        api_json_explicit = 'api_json' in raw or bool(previous.get('api_json'))
        if graph is not None and api_json_explicit and output_node_id not in graph:
            if output_explicit:
                raise ValueError(f'工作流 {item_id} 的输出节点不存在：{output_node_id}')
            output_node_id = _guess_output_node_id(graph)
        if not output_node_id:
            output_node_id = '7'
        result.append(
            {
                'id': item_id,
                'name': str(raw.get('name') or previous.get('name') or item_id).strip() or item_id,
                'path': path,
                'api_json': api_text,
                'input_bindings': bindings,
                'comfyui_instance_id': raw.get('comfyui_instance_id', previous.get('comfyui_instance_id')),
                'comfyui_url': str(comfyui_url or '').strip(),
                'comfyui_token': str(token or ''),
                'output_node_id': output_node_id,
                'enabled': bool(raw.get('enabled', previous.get('enabled', True))),
            }
        )
    if not any(item['enabled'] for item in result):
        raise ValueError('至少需要启用一个 ComfyUI API JSON 工作流')
    return result


def _public_workflows(workflows: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for raw in workflows if isinstance(workflows, list) else []:
        if not isinstance(raw, dict):
            continue
        item = _materialise_workflow(raw)
        item['comfyui_token_configured'] = bool(item.pop('comfyui_token', ''))
        result.append(item)
    return result


def _default_workflow(settings: Settings) -> dict[str, Any]:
    graph = _read_api_graph(settings.workflow_template_path)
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
        item['input_bindings'] = _default_input_bindings(graph)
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
                workflows = _normalise_workflows(None, legacy=legacy)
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
                    (_json(_normalise_workflows(None, legacy=legacy)), legacy["id"]),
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
        from .instances import migrate_instances
        migrate_instances(self)

    def list_comfyui_instances(self) -> list[dict[str, Any]]:
        from .instances import references
        with self._lock:
            return [{**item, "models": references(self, item["id"])} for item in self._list("comfyui_instances")]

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
        if table not in {"llm_providers", "video_models", "prompt_skills", "system_prompts", "model_guides", "comfyui_instances"}:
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
            result["models"] = _provider_models((result["config_json"] or {}).get("models"), result.get("model"))
        if table == "video_models":
            from .model_variants import provider_ids
            result["ir_provider_ids"] = provider_ids(result)
            result.pop("ir_provider_ids_json", None)
            result["workflows_json"] = [_materialise_workflow(item) for item in (_decode_json(result.get("workflows_json"), _legacy_workflow(result)) or []) if isinstance(item, dict)]
            from .instances import hydrate_profile
            result = hydrate_profile(self, result)
        return result

    def get_raw(self, table: str, item_id: str) -> dict[str, Any] | None:
        if table not in {"llm_providers", "video_models", "prompt_skills", "system_prompts", "model_guides", "comfyui_instances"}:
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
        with self._lock:
            self.connection.execute(
                "INSERT INTO request_logs (id,model_id,mode,input_json,normalized_json,ir_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (log_id, model_id, mode, _json(input_data), _json(normalized), _json(ir) if ir is not None else None, now, now),
            )
            self._prune_request_logs(self.connection, self.request_log_max_entries)
            self.connection.commit()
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
        with self._lock:
            self.connection.execute(f"UPDATE request_logs SET {assignment} WHERE id = ?", [*fields.values(), log_id])
            self.connection.commit()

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
        from .chat import externalize_chat_message, public_chat_message, restore_chat_media_references

        if not isinstance(message, dict):
            raise ValueError("会话消息必须是对象")
        with self._lock:
            current_row = self.connection.execute(
                "SELECT * FROM chat_messages WHERE session_id = ? AND id = ?",
                (session_id, message_id),
            ).fetchone()
        if current_row is None:
            return None
        current = self._chat_message(current_row)
        message = restore_chat_media_references(message, current, session_id)
        message = externalize_chat_message(message, settings, session_id)
        message["threadId"] = session_id
        message["id"] = message_id
        now = utc_now()
        with self._lock, self.connection:
            session = self.connection.execute(
                "SELECT deleted FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if session is None or session["deleted"]:
                return None
            cursor = self.connection.execute(
                "UPDATE chat_messages SET role = ?, updated_at = ?, message_json = ? WHERE session_id = ? AND id = ?",
                (str(message.get("role") or "assistant"), now, _json(message), session_id, message_id),
            )
            if cursor.rowcount != 1:
                return None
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
        allowed_tables = {
            "comfyui_instances": {"name", "base_url", "comfyui_token", "description", "enabled", "auth_mode", "auth_username", "proxy_url", "tls_verify"},
            "model_guides": {"name", "description", "system_prompt", "skills_json", "enabled"},
            "llm_providers": {"name", "kind", "base_url", "chat_path", "api_key", "model", "models", "enabled", "config_json"},
            "video_models": {"comfyui_instance_id", "name", "description", "workflow_path", "workflows_json", "comfyui_url", "comfyui_token", "output_node_id", "context_ir_enabled", "ir_provider_id", "ir_provider_ids_json", "ir_use_all", "system_prompt_id", "enabled", "config_json"},
            "prompt_skills": {"slug", "name", "description", "content", "enabled"},
            "system_prompts": {"name", "content", "enabled"},
        }
        if table not in allowed_tables:
            raise ValueError("不支持的配置类型")
        now = utc_now()
        raw_payload_id = str(payload.get("id") or "").strip()
        key = str(item_id).strip() if item_id else (raw_payload_id or (table.rstrip("s") + "-" + uuid.uuid4().hex[:12]))
        result_key = key
        with self._lock, self.connection:
            existing_row = self.connection.execute(f"SELECT * FROM {table} WHERE id = ?", (key,)).fetchone()
            existing_raw = dict(existing_row) if existing_row else {}
            data = {key_name: value for key_name, value in payload.items() if key_name in allowed_tables[table]}
            if table == "comfyui_instances":
                from .instances import canonical_proxy_url, canonical_url
                data["name"] = str(payload.get("name", existing_raw.get("name", ""))).strip()
                if not data["name"]:
                    raise ValueError("请填写实例名称")
                data["base_url"] = canonical_url(payload.get("base_url", existing_raw.get("base_url", "")))
                token = payload.get("comfyui_token")
                data["comfyui_token"] = "" if payload.get("clear_token") else str(token or existing_raw.get("comfyui_token", ""))
                if any(c in data["comfyui_token"] for c in ("\n", "\r")):
                    raise ValueError("Token 不能包含换行")
                data["enabled"] = int(bool(payload.get("enabled", existing_raw.get("enabled", True))))
                auth_mode = str(payload.get("auth_mode", existing_raw.get("auth_mode", "bearer")) or "bearer").strip().lower()
                if auth_mode not in {"bearer", "basic", "none"}:
                    raise ValueError("认证方式必须是 Bearer、HTTP Basic 或无认证")
                data["auth_mode"] = auth_mode
                username = str(payload.get("auth_username", existing_raw.get("auth_username", "comfyui")) or "comfyui").strip()
                if any(c in username for c in ("\n", "\r")):
                    raise ValueError("Basic 用户名不能包含换行")
                if auth_mode == "basic" and not username:
                    raise ValueError("HTTP Basic 认证必须填写用户名")
                data["auth_username"] = username or "comfyui"
                data["proxy_url"] = canonical_proxy_url(payload.get("proxy_url", existing_raw.get("proxy_url", "")))
                data["tls_verify"] = int(bool(payload.get("tls_verify", existing_raw.get("tls_verify", True))))
            if table == "llm_providers":
                from .instances import canonical_proxy_url

                if existing_row and item_id and raw_payload_id and raw_payload_id != key:
                    result_key = raw_payload_id
                if any(c in result_key for c in (":", "/", "\\", "\n", "\r", "\t", " ")):
                    raise ValueError("LLM 提供商 ID 不能包含空格、冒号或斜杠")
                if result_key != key:
                    conflict = self.connection.execute(
                        "SELECT id FROM llm_providers WHERE id = ?",
                        (result_key,),
                    ).fetchone()
                    if conflict is not None:
                        raise ValueError(f"LLM 提供商 ID 已存在：{result_key}")
                    data["id"] = result_key

                provider_config = _decode_json(
                    data.get("config_json", existing_raw.get("config_json", "{}")), {}
                )
                if not isinstance(provider_config, dict):
                    raise ValueError("LLM 提供商高级配置必须是 JSON 对象")
                if "proxy_url" in provider_config:
                    provider_config["proxy_url"] = canonical_proxy_url(provider_config.get("proxy_url", ""))
                if "tls_verify" in provider_config and not isinstance(provider_config["tls_verify"], bool):
                    raise ValueError("LLM TLS 校验开关必须是 true 或 false")
                model_value = payload.get("models", provider_config.get("models"))
                models = _provider_models(
                    model_value,
                    payload.get("model", existing_raw.get("model", "")),
                    strict=True,
                )
                if not models:
                    raise ValueError("LLM 提供商至少需要配置一个模型")
                provider_config["models"] = models
                data["model"] = models[0]["model"]
                data["config_json"] = provider_config
                data.pop("models", None)
            if table == "video_models":
                from .model_variants import provider_ids
                if ":ir:" in key:
                    raise ValueError("模型 ID 不能包含保留的 :ir: 标识")
                ids = payload.get("ir_provider_ids")
                use_all_llms = bool(payload.get("ir_use_all"))
                if use_all_llms:
                    ids = []
                elif ids is None:
                    ids = ([payload["ir_provider_id"]] if payload.get("ir_provider_id") else []) if "ir_provider_id" in payload else provider_ids(existing_raw)
                elif ids == [] and "context_ir_enabled" not in payload:
                    raise ValueError("请至少选择一个 LLM，或使用全部已配置 LLM")
                if not isinstance(ids, list) or any(not isinstance(pid, str) or not pid.strip() for pid in ids):
                    raise ValueError("用于 IR 的 LLM 必须是供应商 ID 数组")
                ids = list(dict.fromkeys(ids))
                data["ir_provider_ids_json"] = _json(ids)
                data["ir_provider_id"] = ids[0] if ids else None
                data.pop("ir_use_all", None)
                validate_generation_config(_decode_json(payload.get("config_json", existing_raw.get("config_json")), {}))
                existing_workflows = _decode_json(existing_raw.get("workflows_json"), None)
                if not isinstance(existing_workflows, list) or not existing_workflows:
                    existing_workflows = _legacy_workflow(existing_raw) if existing_raw else None
                workflow_value = payload.get("workflows_json", payload.get("workflows"))
                legacy = {
                    "workflow_path": payload.get("workflow_path", existing_raw.get("workflow_path", "")),
                    "comfyui_url": payload.get("comfyui_url", existing_raw.get("comfyui_url", "")),
                    "comfyui_token": payload.get("comfyui_token", existing_raw.get("comfyui_token", "")),
                    "output_node_id": payload.get("output_node_id", existing_raw.get("output_node_id", "7")),
                }
                if workflow_value is None and existing_workflows:
                    # Keep a legacy PATCH compatible: scalar fields update the first workflow.
                    workflow_value = [dict(item) for item in existing_workflows]
                    if workflow_value:
                        first = workflow_value[0]
                        for field in ("workflow_path", "comfyui_url", "comfyui_token", "output_node_id", "api_json", "input_bindings"):
                            if field in payload:
                                first[{"workflow_path": "path"}.get(field, field)] = payload[field]
                workflows = _normalise_workflows(workflow_value, legacy=legacy, existing=existing_workflows)
                config = _decode_json(payload.get("config_json", existing_raw.get("config_json")), {})
                context_ir_enabled = bool(payload.get("context_ir_enabled", existing_raw.get("context_ir_enabled", True)))
                guide_id = config.get("guide_id")
                guide = self.get("model_guides", str(guide_id)) if guide_id else None
                if guide_id and not guide:
                    raise ValueError("模型指南不存在")
                if context_ir_enabled and (not guide or not guide.get("enabled")):
                    raise ValueError("启用 Context IR 必须选择已启用的模型指南")
                if context_ir_enabled and any(not (self.get("llm_providers", pid) or {}).get("enabled") for pid in ids):
                    raise ValueError("用于 Context IR 的 LLM 必须全部存在且已启用")
                schema = config.get("parameters_schema")
                if schema:
                    from jsonschema import Draft202012Validator
                    Draft202012Validator.check_schema(schema)
                    if schema.get("type") != "object" or schema.get("additionalProperties") is not False:
                        raise ValueError("扩展参数 Schema 必须是 object 且 additionalProperties=false")
                    keys = set(schema.get("properties", {}))
                    bound = {b["key"].removeprefix("parameters.") for w in workflows for b in w["input_bindings"] if b["key"].startswith("parameters.")}
                    if keys != bound:
                        raise ValueError("扩展参数必须逐一绑定工作流输入")
                if not context_ir_enabled and len(workflows) > 1:
                    raise ValueError("关闭 Context IR 的生成模型只能配置一个 ComfyUI JSON 工作流")
                from .instances import bind_instances
                instance_id, workflows = bind_instances(self, workflows, payload.get("comfyui_instance_id", existing_raw.get("comfyui_instance_id")))
                data["comfyui_instance_id"] = instance_id
                selected = next((item for item in workflows if item["enabled"]), workflows[0])
                data["workflows_json"] = _json(workflows)
                data["workflow_path"] = selected["path"]
                data["comfyui_url"] = ""
                data["comfyui_token"] = ""
                data["output_node_id"] = selected["output_node_id"]
                data["context_ir_enabled"] = int(context_ir_enabled)
            if table == "model_guides":
                skills = _decode_json(data.get("skills_json", existing_raw.get("skills_json")), [])
                from .skill_packages import normalise
                if not isinstance(skills, list):
                    raise ValueError("指南 Skills 必须是数组")
                data["skills_json"] = _json([normalise(s) for s in skills])
            if "config_json" in data and not isinstance(data["config_json"], str):
                data["config_json"] = _json(data["config_json"])
            if not data:
                raise ValueError("配置内容不能为空")
            if existing_row:
                data["updated_at"] = now
                assignment = ", ".join(f"{name} = ?" for name in data)
                self.connection.execute(f"UPDATE {table} SET {assignment} WHERE id = ?", [*data.values(), key])
                if table == "llm_providers" and result_key != key:
                    self._sync_llm_provider_references(key, result_key, now)
            else:
                data["created_at"] = now
                data["updated_at"] = now
                columns = ["id", *data.keys()]
                placeholders = ",".join("?" for _ in columns)
                self.connection.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({placeholders})", [key, *data.values()])
            self.connection.commit()
        return self.get(table, result_key) or {}

    def _sync_llm_provider_references(self, old_id: str, new_id: str | None, now: str) -> None:
        from .model_variants import provider_ids

        rows = self.connection.execute(
            "SELECT id, ir_provider_id, ir_provider_ids_json, config_json FROM video_models"
        ).fetchall()
        for row in rows:
            raw = dict(row)
            ids = provider_ids(raw)
            updated_ids: list[str] = []
            changed = False
            for pid in ids:
                if pid == old_id:
                    changed = True
                    if new_id:
                        updated_ids.append(new_id)
                else:
                    updated_ids.append(pid)
            updated_ids = list(dict.fromkeys(updated_ids))

            current_primary = raw.get("ir_provider_id")
            if current_primary == old_id:
                changed = True
                next_primary = new_id if new_id else (updated_ids[0] if updated_ids else None)
            elif updated_ids and current_primary not in updated_ids:
                changed = True
                next_primary = updated_ids[0]
            else:
                next_primary = current_primary

            config = _decode_json(raw.get("config_json"), {})
            config_changed = False
            if isinstance(config, dict) and isinstance(config.get("media_understanding"), dict):
                mu = dict(config["media_understanding"])
                for field in ("vision_provider_id", "asr_provider_id"):
                    if mu.get(field) == old_id:
                        if new_id:
                            mu[field] = new_id
                        else:
                            mu.pop(field, None)
                        config_changed = True
                if config_changed:
                    config = {**config, "media_understanding": mu}

            if changed or config_changed:
                self.connection.execute(
                    """
                    UPDATE video_models
                    SET ir_provider_id = ?, ir_provider_ids_json = ?, config_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        next_primary,
                        _json(updated_ids),
                        _json(config) if config_changed else raw.get("config_json") or "{}",
                        now,
                        raw["id"],
                    ),
                )

    def delete(self, table: str, item_id: str) -> bool:
        if table not in {"llm_providers", "video_models", "prompt_skills", "system_prompts", "model_guides", "comfyui_instances"}:
            raise ValueError("不支持的配置类型")
        with self._lock, self.connection:
            if table == "comfyui_instances":
                from .instances import references
                used = references(self, item_id)
                if used:
                    raise ValueError("实例仍被生成模型引用，请先切换实例：" + "、".join(m["name"] for m in used))
            if table == "model_guides" and self.connection.execute("SELECT 1 FROM video_models WHERE json_extract(config_json, '$.guide_id')=?", (item_id,)).fetchone():
                raise ValueError("此指南仍被生成模型引用，请先更换模型指南")
            cursor = self.connection.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))
            if table == "llm_providers" and cursor.rowcount == 1:
                self._sync_llm_provider_references(item_id, None, utc_now())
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
            result["models"] = _provider_models((result["config_json"] or {}).get("models"), result.get("model"))
        if "skills_json" in result:
            from .skill_packages import materialize
            result["skills_json"] = [materialize(s) for s in _decode_json(result["skills_json"], [])]
        if "workflows_json" in result:
            from .model_variants import provider_ids
            result["ir_provider_ids"] = provider_ids(result)
            result.pop("ir_provider_ids_json", None)
            workflows = _decode_json(result.get("workflows_json"), _legacy_workflow(result))
            result["workflows_json"] = _public_workflows(workflows)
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



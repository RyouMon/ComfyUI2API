from __future__ import annotations

from typing import Any

from comfyui2api.core.clock import utc_now
from comfyui2api.core.config import Settings
from comfyui2api.persistence.bindings import default_input_bindings
from comfyui2api.persistence.database import AdminDatabase
from comfyui2api.persistence.json_fields import encode_json as _json
from comfyui2api.persistence.workflows import (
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


class DefaultRecords(AdminDatabase):
    def seed_defaults(self, settings: Settings) -> None:
        now = utc_now()
        with self._lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            self._seed_providers(settings, now)
            self._seed_prompts(now)
            if settings.seed_comfyui_models:
                self._seed_models(settings, now, _json([_default_workflow(settings)]))

    def _seed_providers(self, settings, now):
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

    def _seed_prompts(self, now):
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
        official = self.connection.execute("SELECT id FROM prompt_skills WHERE id = ?", (self.policy.skill_id,)).fetchone()
        if official is None:
            self.connection.execute(
                "INSERT INTO prompt_skills (id,slug,name,description,content,enabled,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (self.policy.skill_id, "minimax-official-h3-prompt-writing", "MiniMax 官方 · H3 Prompt Writing",
                 "MiniMax-AI/MiniMax-H3 官方原文，附基础模式和全能参考指南，按生成模式加载。",
                 self.policy.official_text("SKILL.md"), 1, now, now))
            self.connection.execute(
                "UPDATE prompt_skills SET enabled=0, name=?, description=?, updated_at=? WHERE id=? AND name=?",
                ("H3 Context IR · 旧版自研规则", "旧版自研简化模板，已由官方技能替代，保留供查阅。", now,
                 "skill-h3-context-ir", "MiniMax H3 Context IR"))
        self.connection.execute(
            "UPDATE system_prompts SET content=?,updated_at=? WHERE id=? AND content=?",
            (self.policy.default_system, now, "system-h3-context-ir",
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
                    self.policy.default_system,
                    1,
                    now,
                    now,
                ),
            )

    def _seed_models(self, settings, now, default_workflow_json):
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

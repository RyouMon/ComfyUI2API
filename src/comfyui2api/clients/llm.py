from __future__ import annotations

import json
import re
from typing import Any

import httpx

from comfyui2api.core.config import Settings
from comfyui2api.core.connection_urls import canonical_proxy_url
from comfyui2api.core.exceptions import LLMError as LLMError


def _strip_json(value: str) -> str:
    text = value.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start : end + 1]
    return text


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


def _provider_config(provider: dict[str, Any]) -> dict[str, Any]:
    config = provider.get("config_json")
    if isinstance(config, str):
        try:
            config = json.loads(config)
        except (TypeError, ValueError, json.JSONDecodeError):
            config = {}
    return config if isinstance(config, dict) else {}


def _model_config(provider: dict[str, Any], model: str) -> dict[str, Any]:
    config = _provider_config(provider)
    values = provider.get("models")
    if not isinstance(values, list):
        values = config.get("models")
    for item in values if isinstance(values, list) else []:
        if (
            isinstance(item, dict)
            and str(item.get("model") or item.get("id") or "").strip() == model
        ):
            return item
    return {}


def _token_budget(
    provider: dict, config: dict, model: str, max_tokens: int | None
) -> tuple[int | None, int]:
    model_config = _model_config(provider, model)
    configured_context_length = model_config.get(
        "context_length", config.get("context_length")
    )
    context_length = _positive_integer(configured_context_length)
    if configured_context_length not in (None, "") and context_length is None:
        raise LLMError("LLM 上下文长度必须是正整数", "LLM_CONFIG_INVALID")
    if max_tokens is None:
        configured_max_tokens = model_config.get("max_tokens", config.get("max_tokens"))
        max_tokens = _positive_integer(configured_max_tokens) or 4096
    else:
        max_tokens = _positive_integer(max_tokens)
        if max_tokens is None:
            raise LLMError("LLM 输出额度必须是正整数", "LLM_CONFIG_INVALID")
    return context_length, max_tokens


def _chat_endpoint(
    provider: dict, config: dict, api_key: str, base_url: str
) -> tuple[bool, str, dict]:
    source = str(config.get("source") or "").strip().lower()
    is_local_provider = provider.get("kind") == "local" or source == "localai"
    if not api_key and not is_local_provider:
        raise LLMError("LLM 供应商尚未配置 API Key", "LLM_KEY_MISSING")
    path = str(provider.get("chat_path") or "/chat/completions")
    url = path if path.startswith("http") else base_url + "/" + path.lstrip("/")
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return is_local_provider, url, headers


def _configure_completion(
    payload: dict,
    model: str,
    config: dict,
    is_local_provider: bool,
    response_format: dict | None,
) -> None:
    # DeepSeek's OpenAI-compatible API defaults to thinking. A prompt adapter
    # needs a final caption; a reasoning-only reply can consume its entire budget.
    deepseek = model.lower()
    if "deepseek" in deepseek and ("flash" in deepseek or "v4" in deepseek):
        payload["thinking"] = {
            "type": "enabled" if config.get("enable_thinking") is True else "disabled"
        }
    if response_format is not None:
        if is_local_provider:
            payload["metadata"] = {
                "response_format": json.dumps(
                    response_format, ensure_ascii=False, separators=(",", ":")
                ),
                "chat_template_kwargs": json.dumps(
                    {"enable_thinking": False}, separators=(",", ":")
                ),
            }
        else:
            payload["response_format"] = response_format
    elif is_local_provider:
        payload["metadata"] = {
            "chat_template_kwargs": json.dumps(
                {"enable_thinking": False}, separators=(",", ":")
            ),
        }


class OpenAICompatibleClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.last_response_metadata: dict[str, Any] = {}

    @staticmethod
    def _client_options(provider: dict[str, Any]) -> dict[str, Any]:
        """Build per-provider transport options from the control-plane config.

        LLM providers may live on another LAN host that the Docker bridge cannot
        route to directly.  Keep that routing decision with the provider record
        instead of falling back to process-wide proxy environment variables.
        """
        config = provider.get("config_json")
        if isinstance(config, str):
            try:
                config = json.loads(config)
            except (TypeError, ValueError, json.JSONDecodeError):
                config = {}
        if not isinstance(config, dict):
            config = {}

        options: dict[str, Any] = {}
        raw_proxy = config.get("proxy_url") or config.get("proxy")
        if raw_proxy:
            try:
                proxy_url = canonical_proxy_url(str(raw_proxy))
            except ValueError as exc:
                raise LLMError("LLM 代理地址无效", "LLM_CONFIG_INVALID") from exc
            if proxy_url:
                options["proxy"] = proxy_url

        if "tls_verify" in config:
            tls_verify = config["tls_verify"]
            if not isinstance(tls_verify, bool):
                raise LLMError("LLM TLS 校验开关无效", "LLM_CONFIG_INVALID")
            options["verify"] = tls_verify
        return options

    async def _post_completion(
        self,
        provider: dict,
        url: str,
        headers: dict,
        payload: dict,
        model: str,
        base_url: str,
    ) -> httpx.Response:
        timeout = httpx.Timeout(self.settings.comfyui_timeout_seconds, connect=20.0)
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                trust_env=False,
                **self._client_options(provider),
            ) as client:
                response = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMError(
                f"LLM 请求超时：{provider.get('id') or model}（{base_url}）",
                "LLM_TIMEOUT",
            ) from exc
        except httpx.RequestError as exc:
            raise LLMError(
                f"无法连接 LLM 供应商：{provider.get('id') or model}（{base_url}）：{exc}",
                "LLM_UNAVAILABLE",
            ) from exc
        if response.status_code >= 400:
            detail = response.text[:1000]
            raise LLMError(
                f"LLM 返回 HTTP {response.status_code}: {detail}", "LLM_HTTP"
            )
        return response

    def _read_completion(
        self,
        response: httpx.Response,
        model: str,
        max_tokens: int,
        context_length: int | None,
    ) -> str:
        try:
            result = json.loads(response.content.decode("utf-8"))
            choice = result["choices"][0]
            self.last_response_metadata = {
                "model": model,
                "finish_reason": choice.get("finish_reason"),
                "usage": result.get("usage", {}),
                "max_tokens": max_tokens,
                "context_length": context_length,
            }
            content = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                "LLM 响应缺少 choices.message.content", "LLM_PROTOCOL"
            ) from exc
        if choice.get("finish_reason") == "length":
            raise LLMError(
                f"LLM 输出额度（{max_tokens} tokens）已耗尽，未获得完整提示词；请关闭推理模式或增加输出额度",
                "LLM_OUTPUT_LIMIT",
            )
        if isinstance(content, list):
            content = "".join(
                str(part.get("text", "")) if isinstance(part, dict) else str(part)
                for part in content
            )
        if not isinstance(content, str) or not content.strip():
            raise LLMError("LLM 没有返回内容", "LLM_PROTOCOL")
        return content

    async def complete(
        self,
        provider: dict[str, Any],
        messages: list[dict[str, Any]],
        *,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str:
        base_url = str(provider.get("base_url") or "").rstrip("/")
        model = str(provider.get("model") or "").strip()
        if not base_url or not model:
            raise LLMError("LLM 供应商缺少接口地址或模型名称", "LLM_CONFIG_INVALID")
        api_key = str(provider.get("api_key") or "").strip()
        config = _provider_config(provider)
        context_length, max_tokens = _token_budget(provider, config, model, max_tokens)
        is_local_provider, url, headers = _chat_endpoint(
            provider, config, api_key, base_url
        )
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
            "top_p": 0.9,
            "max_tokens": max_tokens,
        }
        self.last_response_metadata = {
            "model": model,
            "max_tokens": max_tokens,
            "context_length": context_length,
        }
        _configure_completion(
            payload, model, config, is_local_provider, response_format
        )
        response = await self._post_completion(
            provider, url, headers, payload, model, base_url
        )
        return self._read_completion(response, model, max_tokens, context_length)

"""Native Anthropic Messages API provider with adaptive and manual thinking."""

from __future__ import annotations

from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..retrying import EmptyResponseError, TruncatedResponseError
from ..thinking import ThinkingControl
from ..transport import Messages, ProviderAdapter, RequestContext, ResolvedModel
from ..usage import UsageSample, make_usage_sample
from ._openai_compatible import deep_merge

DEFAULT_BASE_URL = "https://api.anthropic.com"
DEFAULT_API_KEY_ENV = "ANTHROPIC_API_KEY"
DEFAULT_ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MAX_OUTPUT_TOKENS = 8192
_JSON_MODE_INSTRUCTION = "Output must be valid json."

ThinkingType = Literal["off", "enabled", "adaptive"]
ThinkingDisplay = Literal["summarized", "omitted"]


class AnthropicConnectionOptions(BaseModel):
    """Headers that identify the Messages protocol version."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    anthropic_version: str = DEFAULT_ANTHROPIC_VERSION


class AnthropicOptions(BaseModel):
    """Anthropic Messages request options.

    ``thinking="enabled"`` uses ``budget_tokens``; ``thinking="adaptive"`` uses
    ``effort`` through ``output_config``. ``thinking="off"`` sends ``disabled``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    thinking: ThinkingType = "adaptive"
    budget_tokens: int | None = Field(default=None, ge=1024)
    effort: str | None = "high"
    thinking_display: ThinkingDisplay | None = None
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    request_overrides: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_thinking(self) -> AnthropicOptions:
        if self.thinking == "enabled" and self.budget_tokens is None:
            raise ValueError("thinking='enabled' requires budget_tokens")
        if self.thinking != "enabled" and self.budget_tokens is not None:
            raise ValueError("budget_tokens requires thinking='enabled'")
        return self


def _thinking_update(level: str) -> dict[str, Any]:
    if level == "off":
        return {"thinking": "off", "budget_tokens": None, "effort": None}
    effort = "low" if level == "minimal" else level
    return {"thinking": "adaptive", "effort": effort, "budget_tokens": None}


def _thinking_read(options: dict[str, Any]) -> str | None:
    thinking = options.get("thinking")
    if thinking == "off":
        return "off"
    if thinking == "adaptive":
        return options.get("effort") or "high"
    return None


def convert_messages(messages: Messages) -> tuple[str | None, list[dict[str, Any]]]:
    """Move system prompts to the top-level field and keep user/assistant turns."""
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role", "user")
        content = message.get("content", "") or ""
        if role == "system":
            if content.strip():
                system_parts.append(content)
        else:
            converted.append(
                {"role": "assistant" if role == "assistant" else "user", "content": content}
            )
    return ("\n\n".join(system_parts) if system_parts else None), converted


def _with_json_instruction(
    system: str | None, messages: list[dict[str, Any]]
) -> tuple[str | None, list[dict[str, Any]]]:
    """Anthropic has no response_format; make the JSON requirement explicit in text."""
    instructions = [system, _JSON_MODE_INSTRUCTION] if system else [_JSON_MODE_INSTRUCTION]
    updated = [dict(message) for message in messages]
    for message in reversed(updated):
        if message.get("role") == "user":
            content = str(message.get("content", ""))
            if "json" not in content.lower():
                message["content"] = f"{content}\n\n{_JSON_MODE_INSTRUCTION}"
            break
    return "\n\n".join(instructions), updated


def build_request_body(
    model_config: ResolvedModel[AnthropicOptions],
    messages: Messages,
    *,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Build a native ``POST /v1/messages`` body."""
    options = model_config.options
    system, converted = convert_messages(messages)
    if json_mode:
        system, converted = _with_json_instruction(system, converted)

    limit = max_tokens if max_tokens is not None else DEFAULT_MAX_OUTPUT_TOKENS
    body: dict[str, Any] = {
        "model": model_config.model,
        "max_tokens": limit,
        "messages": converted,
    }
    if system:
        body["system"] = system

    display = {"display": options.thinking_display} if options.thinking_display is not None else {}
    if options.thinking == "off":
        body["thinking"] = {"type": "disabled"}
    elif options.thinking == "enabled":
        if options.budget_tokens is None or options.budget_tokens >= limit:
            raise ValueError(
                "Anthropic manual thinking requires budget_tokens lower than max_tokens"
            )
        body["thinking"] = {
            "type": "enabled",
            "budget_tokens": options.budget_tokens,
            **display,
        }
    else:
        body["thinking"] = {"type": "adaptive", **display}
        if options.effort:
            body["output_config"] = {"effort": options.effort}

    # Manual extended thinking on several models only accepts the default temperature
    # and sampling values, so omit caller-provided ones in that mode.
    if options.thinking != "enabled":
        if options.temperature is not None:
            body["temperature"] = options.temperature
        if options.top_p is not None:
            body["top_p"] = options.top_p
        if options.top_k is not None:
            body["top_k"] = options.top_k

    if options.request_overrides:
        body = deep_merge(body, options.request_overrides)
    return body


def normalize_anthropic_usage(usage: Any, *, max_tokens: int | None = None) -> UsageSample | None:
    """Normalize Anthropic's exclusive input counters and thinking-token detail."""
    if not isinstance(usage, dict):
        return None
    input_tokens = usage.get("input_tokens", 0)
    cache_read = usage.get("cache_read_input_tokens")
    cache_write = usage.get("cache_creation_input_tokens")
    output_tokens = usage.get("output_tokens", 0)
    prompt_tokens = (
        (input_tokens if isinstance(input_tokens, int) else 0)
        + (cache_read if isinstance(cache_read, int) else 0)
        + (cache_write if isinstance(cache_write, int) else 0)
    )
    details = usage.get("output_tokens_details")
    thinking_tokens = details.get("thinking_tokens") if isinstance(details, dict) else None
    return make_usage_sample(
        {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": output_tokens,
        },
        cache_hit_tokens=cache_read if isinstance(cache_read, int) else None,
        cache_write_tokens=cache_write if isinstance(cache_write, int) else None,
        uncached_tokens=input_tokens if isinstance(input_tokens, int) else None,
        max_tokens=max_tokens,
        thinking_tokens=thinking_tokens if isinstance(thinking_tokens, int) else None,
    )


class AnthropicClient(ProviderAdapter):
    """Messages API over HTTP; no OpenAI-compatible translation is involved."""

    connection_options = AnthropicConnectionOptions
    thinking_control = ThinkingControl(
        ("off", "minimal", "low", "medium", "high", "xhigh", "max"),
        _thinking_update,
        _thinking_read,
        "request_overrides",
        ("thinking", "output_config"),
    )
    default_base_url = DEFAULT_BASE_URL
    default_api_key_env = DEFAULT_API_KEY_ENV
    requires_api_key = True

    def __init__(self, cfg, *, credentials: tuple[str | None] | None = None):
        super().__init__(cfg, credentials=credentials)
        self.anthropic_version = AnthropicConnectionOptions.model_validate(
            cfg.model_extra or {}
        ).anthropic_version

    @classmethod
    def output_limit(cls, options: BaseModel, hint: int | None, explicit: int | None) -> int | None:
        # Messages requires max_tokens, so use a service-sized default when the workflow
        # has no opinion. A manual thinking budget must remain strictly below it.
        limit = explicit if explicit is not None else hint
        if limit is None:
            limit = DEFAULT_MAX_OUTPUT_TOKENS
        budget = getattr(options, "budget_tokens", None)
        if (
            getattr(options, "thinking", None) == "enabled"
            and budget is not None
            and budget >= limit
        ):
            raise ValueError(
                "Anthropic manual thinking requires max_output_tokens greater than budget_tokens"
            )
        return limit

    def _ensure_client(self) -> httpx.Client:
        with self._client_lock:
            if self._client is None:
                self.validate_credentials()
                headers = {
                    "content-type": "application/json",
                    "anthropic-version": self.anthropic_version,
                }
                if api_key := self.api_key():
                    headers["x-api-key"] = api_key
                self._client = httpx.Client(
                    base_url=(self.base_url or self.default_base_url or "").rstrip("/"),
                    timeout=self.cfg.timeout,
                    headers=headers,
                )
        return self._client

    def list_models(self) -> list[str]:
        client = self._ensure_client()
        names: list[str] = []
        after_id: str | None = None
        while True:
            params: dict[str, Any] = {"limit": 1000}
            if after_id is not None:
                params["after_id"] = after_id
            response = client.get("/v1/models", params=params)
            response.raise_for_status()
            payload = response.json()
            names.extend(
                str(item["id"])
                for item in payload.get("data", [])
                if isinstance(item, dict) and item.get("id")
            )
            last_id = payload.get("last_id")
            if not payload.get("has_more") or last_id is None:
                break
            after_id = str(last_id)
        return names

    def _request(
        self,
        messages: Messages,
        model: ResolvedModel[AnthropicOptions],
        *,
        json_mode: bool,
        context: RequestContext,
    ) -> str:
        body = build_request_body(
            model, messages, json_mode=json_mode, max_tokens=context.max_tokens
        )
        response = self._ensure_client().post("/v1/messages", json=body)
        response.raise_for_status()
        data = response.json()
        context.record_usage(
            normalize_anthropic_usage(data.get("usage"), max_tokens=context.max_tokens)
        )
        if str(data.get("stop_reason") or "").lower() == "max_tokens":
            raise TruncatedResponseError("Anthropic response was truncated at max_tokens")
        blocks = data.get("content") or []
        text = "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        )
        if not text.strip():
            raise EmptyResponseError("Anthropic response content is empty")
        return text


def preset_model() -> ResolvedModel[AnthropicOptions]:
    return ResolvedModel("claude-sonnet-5", AnthropicOptions())

"""Call DeepSeek through its native OpenAI-compatible endpoint."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..thinking import effort_control
from ..transport import Messages, ResolvedModel
from ..usage import UsageSample, make_usage_sample, read_usage_counter
from ._openai_compatible import (
    OpenAICompatibleBaseClient,
    base_request_kwargs,
    deep_merge,
)

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_API_KEY_ENV = "DEEPSEEK_API_KEY"

# DeepSeek documents only ``high`` and ``max`` on the wire. For compatibility it maps
# ``low``/``medium`` to ``high`` and ``xhigh`` to ``max``; Wenyi normalizes before sending
# so the request body shows the value the service will actually use.
_DEEPSEEK_EFFORT = {
    "minimal": "low",
    "low": "low",
    "medium": "high",
    "high": "high",
    "xhigh": "max",
    "max": "max",
}


def normalize_deepseek_effort(effort: str) -> str:
    """Map any Wenyi effort to DeepSeek's documented wire value."""
    return _DEEPSEEK_EFFORT.get(effort.lower(), effort)


def normalize_deepseek_usage(usage: Any, *, max_tokens: int | None = None) -> UsageSample | None:
    """Normalize DeepSeek's top-level cache counters into shared usage accounting."""
    if usage is None:
        return None
    miss = read_usage_counter(usage, "prompt_cache_miss_tokens")
    reported_max_tokens = read_usage_counter(usage, "max_tokens")
    return make_usage_sample(
        usage,
        cache_hit_tokens=read_usage_counter(usage, "prompt_cache_hit_tokens"),
        cache_miss_tokens=miss or 0,
        cache_write_tokens=0,
        uncached_tokens=miss,
        max_tokens=reported_max_tokens if reported_max_tokens is not None else max_tokens,
    )


class DeepSeekOptions(BaseModel):
    """DeepSeek-specific model request options."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    thinking: bool = True
    reasoning_effort: str = "high"
    extra_body: dict[str, Any] = Field(default_factory=dict)


def preset_model() -> ResolvedModel[DeepSeekOptions]:
    return ResolvedModel("deepseek-flash", DeepSeekOptions())


def build_request_kwargs(
    model_config: ResolvedModel[DeepSeekOptions],
    messages: Messages,
    *,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Convert generic arguments into DeepSeek thinking-mode request parameters."""
    kwargs = base_request_kwargs(model_config.model, messages, json_mode=json_mode)
    extra_body: dict[str, Any] = {
        "thinking": {"type": "enabled" if model_config.options.thinking else "disabled"}
    }
    if model_config.options.thinking:
        kwargs["reasoning_effort"] = normalize_deepseek_effort(
            model_config.options.reasoning_effort
        )
    if model_config.options.extra_body:
        extra_body = deep_merge(extra_body, model_config.options.extra_body)
    kwargs["extra_body"] = extra_body
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    return kwargs


class DeepSeekClient(OpenAICompatibleBaseClient[DeepSeekOptions]):
    thinking_control = effort_control("off", "minimal", "low", "medium", "high", "xhigh", "max")
    default_base_url = DEFAULT_BASE_URL
    default_api_key_env = DEFAULT_API_KEY_ENV
    requires_api_key = True

    def _normalize_usage(self, usage: Any, *, max_tokens: int | None = None) -> UsageSample | None:
        """Normalize DeepSeek's top-level cache fields into shared usage accounting."""
        return normalize_deepseek_usage(usage, max_tokens=max_tokens)

    def _build_request_kwargs(
        self,
        model_config: ResolvedModel[DeepSeekOptions],
        messages: Messages,
        *,
        json_mode: bool,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        """Build final request arguments for the selected DeepSeek model."""
        return build_request_kwargs(
            model_config,
            messages,
            json_mode=json_mode,
            max_tokens=max_tokens,
        )

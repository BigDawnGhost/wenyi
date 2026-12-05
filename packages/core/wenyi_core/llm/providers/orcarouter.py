"""OrcaRouter's OpenAI-compatible endpoint and unified effort syntax."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..thinking import ThinkingControl
from ..transport import Messages, ResolvedModel
from ._openai_compatible import (
    OpenAICompatibleBaseClient,
    base_request_kwargs,
    deep_merge,
)

DEFAULT_BASE_URL = "https://api.orcarouter.ai/v1"
DEFAULT_API_KEY_ENV = "ORCAROUTER_API_KEY"

# OrcaRouter documents low/medium/high for every reasoning model and minimal/max on
# some models. It has no universal ``none`` or ``xhigh``, so Wenyi does not offer them.
_EFFORT_LEVELS = ("minimal", "low", "medium", "high", "max")


def _thinking_update(level: str) -> dict[str, Any]:
    return {"thinking": True, "reasoning_effort": level}


def _thinking_read(options: dict[str, Any]) -> str | None:
    return options.get("reasoning_effort") if options.get("thinking") else None


class OrcaRouterOptions(BaseModel):
    """OrcaRouter model options using its unified reasoning_effort field."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    thinking: bool = True
    reasoning_effort: str = "high"
    extra_body: dict[str, Any] = Field(default_factory=dict)


def build_request_kwargs(
    model_config: ResolvedModel[OrcaRouterOptions],
    messages: Messages,
    *,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Build OrcaRouter Chat Completions arguments."""
    kwargs = base_request_kwargs(model_config.model, messages, json_mode=json_mode)
    options = model_config.options
    if options.thinking:
        kwargs["reasoning_effort"] = options.reasoning_effort
    extra_body = dict(options.extra_body)
    if extra_body:
        kwargs["extra_body"] = deep_merge({}, extra_body)
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    return kwargs


class OrcaRouterClient(OpenAICompatibleBaseClient[OrcaRouterOptions]):
    thinking_control = ThinkingControl(
        _EFFORT_LEVELS,
        _thinking_update,
        _thinking_read,
        "extra_body",
        ("thinking", "reasoning", "reasoning_effort"),
    )
    default_base_url = DEFAULT_BASE_URL
    default_api_key_env = DEFAULT_API_KEY_ENV
    requires_api_key = True

    def _build_request_kwargs(
        self,
        model_config: ResolvedModel[OrcaRouterOptions],
        messages: Messages,
        *,
        json_mode: bool,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        return build_request_kwargs(
            model_config,
            messages,
            json_mode=json_mode,
            max_tokens=max_tokens,
        )

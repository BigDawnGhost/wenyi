"""vLLM's reasoning controls on its OpenAI-compatible endpoint."""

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

DEFAULT_BASE_URL = "http://localhost:8000/v1"

# vLLM interprets reasoning_effort through the model's chat template: low/medium/high
# enable thinking and none disables it. Normalize unsupported Wenyi levels to the nearest
# documented value, while chat_template_kwargs remains an explicit per-request override.
_VLLM_EFFORT = {
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "high",
    "max": "high",
}


def normalize_vllm_effort(effort: str) -> str:
    return _VLLM_EFFORT.get(effort.lower(), effort)


class VLLMOptions(BaseModel):
    """vLLM model options, including explicit chat-template overrides."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    thinking: bool | None = None
    reasoning_effort: str = "high"
    chat_template_kwargs: dict[str, Any] = Field(default_factory=dict)
    extra_body: dict[str, Any] = Field(default_factory=dict)


def build_request_kwargs(
    model_config: ResolvedModel[VLLMOptions],
    messages: Messages,
    *,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Build vLLM Chat Completions arguments, leaving the template in control."""
    kwargs = base_request_kwargs(model_config.model, messages, json_mode=json_mode)
    options = model_config.options
    if options.thinking is False:
        kwargs["reasoning_effort"] = "none"
    elif options.thinking or "reasoning_effort" in options.model_fields_set:
        kwargs["reasoning_effort"] = normalize_vllm_effort(options.reasoning_effort)
    extra_body = dict(options.extra_body)
    if options.chat_template_kwargs:
        extra_body = deep_merge(extra_body, {"chat_template_kwargs": options.chat_template_kwargs})
    if extra_body:
        kwargs["extra_body"] = extra_body
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    return kwargs


def _thinking_update(level: str) -> dict[str, Any]:
    if level == "off":
        return {"thinking": False}
    return {"thinking": True, "reasoning_effort": level}


def _thinking_read(options: dict[str, Any]) -> str | None:
    if options.get("thinking") is False:
        return "off"
    return options.get("reasoning_effort") if options.get("thinking") else None


class VLLMClient(OpenAICompatibleBaseClient[VLLMOptions]):
    thinking_control = ThinkingControl(
        ("off", "minimal", "low", "medium", "high", "xhigh", "max"),
        _thinking_update,
        _thinking_read,
        "extra_body",
        ("thinking", "reasoning", "reasoning_effort", "chat_template_kwargs"),
    )
    default_base_url = DEFAULT_BASE_URL

    def _build_request_kwargs(
        self,
        model_config: ResolvedModel[VLLMOptions],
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

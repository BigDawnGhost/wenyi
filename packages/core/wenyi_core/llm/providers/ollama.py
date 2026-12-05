"""Ollama's native ``/api/chat`` endpoint and its ``think`` control."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..retrying import EmptyResponseError, TruncatedResponseError
from ..thinking import ThinkingControl
from ..transport import Messages, ProviderAdapter, RequestContext, ResolvedModel
from ..usage import UsageSample, make_usage_sample
from ._openai_compatible import deep_merge

DEFAULT_BASE_URL = "http://localhost:11434"

# Ollama models define ``think`` as a boolean or a short level (low/medium/high).
# Map the shared Wenyi levels to values the native API understands.
_OLLAMA_THINK = {
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "high",
    "max": "high",
}


def normalize_ollama_think(think: str) -> str:
    """Map a Wenyi thinking level to Ollama's native ``think`` value."""
    return _OLLAMA_THINK.get(think.lower(), think)


class OllamaOptions(BaseModel):
    """Native Ollama model controls; ``parameters`` maps to its request ``options``."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    think: bool | str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    request_overrides: dict[str, Any] = Field(default_factory=dict)


def build_request_body(
    model_config: ResolvedModel[OllamaOptions],
    messages: Messages,
    *,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Build a native Ollama chat request body."""
    options = model_config.options
    body: dict[str, Any] = {
        "model": model_config.model,
        "messages": [dict(message) for message in messages],
        "stream": False,
    }
    if options.think is not None:
        body["think"] = (
            normalize_ollama_think(options.think)
            if isinstance(options.think, str)
            else options.think
        )
    if json_mode:
        body["format"] = "json"
    parameters = dict(options.parameters)
    if max_tokens is not None:
        parameters["num_predict"] = max_tokens
    if parameters:
        body["options"] = parameters
    if options.request_overrides:
        body = deep_merge(body, options.request_overrides)
    return body


def normalize_ollama_usage(usage: Any, *, max_tokens: int | None = None) -> UsageSample | None:
    """Normalize native prompt/eval counters into the shared usage sample."""
    if usage is None:
        return None
    return make_usage_sample(
        {
            "prompt_tokens": usage.get("prompt_eval_count", 0),
            "completion_tokens": usage.get("eval_count", 0),
        },
        max_tokens=max_tokens,
    )


def _thinking_update(level: str) -> dict[str, Any]:
    return {"think": False} if level == "off" else {"think": level}


def _thinking_read(options: dict[str, Any]) -> str | None:
    think = options.get("think")
    if think is False:
        return "off"
    return think if isinstance(think, str) else None


class OllamaClient(ProviderAdapter):
    """Ollama's native API keeps ``think`` separate from OpenAI-compatible fields."""

    default_base_url = DEFAULT_BASE_URL
    requires_api_key = False
    thinking_control = ThinkingControl(
        ("off", "minimal", "low", "medium", "high", "xhigh", "max"),
        _thinking_update,
        _thinking_read,
        "request_overrides",
        ("think",),
    )

    def _native_base_url(self) -> str:
        base = (self.base_url or self.default_base_url or "").rstrip("/")
        # Existing configurations may still point at the OpenAI-compatible /v1 root.
        return base[:-3] if base.endswith("/v1") else base

    def _ensure_client(self) -> httpx.Client:
        with self._client_lock:
            if self._client is None:
                self.validate_credentials()
                headers = {}
                if api_key := self.api_key():
                    headers["Authorization"] = f"Bearer {api_key}"
                self._client = httpx.Client(
                    base_url=self._native_base_url(),
                    timeout=self.cfg.timeout,
                    headers=headers,
                )
        return self._client

    def list_models(self) -> list[str]:
        response = self._ensure_client().get("/api/tags")
        response.raise_for_status()
        return [
            str(item["name"])
            for item in response.json().get("models", [])
            if isinstance(item, dict) and item.get("name")
        ]

    def _request(
        self,
        messages: Messages,
        model: ResolvedModel[OllamaOptions],
        *,
        json_mode: bool,
        context: RequestContext,
    ) -> str:
        body = build_request_body(
            model, messages, json_mode=json_mode, max_tokens=context.max_tokens
        )
        response = self._ensure_client().post("/api/chat", json=body)
        response.raise_for_status()
        data = response.json()
        message = data.get("message") or {}
        content = message.get("content") if isinstance(message, dict) else None
        text = content if isinstance(content, str) else ""
        done_reason = str(data.get("done_reason") or "").lower()
        context.record_usage(normalize_ollama_usage(data, max_tokens=context.max_tokens))
        if done_reason == "length":
            raise TruncatedResponseError("Ollama response was truncated at the token limit")
        if not text.strip():
            raise EmptyResponseError("Ollama response content is empty")
        return text

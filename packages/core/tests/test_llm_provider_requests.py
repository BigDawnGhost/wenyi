"""Exact provider request bodies for reasoning controls, without network access."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from wenyi_core.llm.configuration import ModelConfig, ProviderConfig
from wenyi_core.llm.providers.anthropic import (
    AnthropicClient,
    AnthropicOptions,
    normalize_anthropic_usage,
)
from wenyi_core.llm.providers.anthropic import (
    build_request_body as anthropic_body,
)
from wenyi_core.llm.providers.anthropic_compatible import AnthropicCompatibleClient
from wenyi_core.llm.providers.deepseek import (
    DeepSeekOptions,
    normalize_deepseek_effort,
)
from wenyi_core.llm.providers.deepseek import (
    build_request_kwargs as deepseek_body,
)
from wenyi_core.llm.providers.gemini import GeminiClient, GeminiOptions
from wenyi_core.llm.providers.ollama import (
    OllamaClient,
    OllamaOptions,
    normalize_ollama_usage,
)
from wenyi_core.llm.providers.ollama import (
    build_request_body as ollama_body,
)
from wenyi_core.llm.providers.openai import OpenAIOptions
from wenyi_core.llm.providers.openai import build_request_kwargs as openai_body
from wenyi_core.llm.providers.openrouter import OpenRouterOptions
from wenyi_core.llm.providers.openrouter import build_request_kwargs as openrouter_body
from wenyi_core.llm.providers.orcarouter import OrcaRouterClient, OrcaRouterOptions
from wenyi_core.llm.providers.orcarouter import build_request_kwargs as orcarouter_body
from wenyi_core.llm.providers.vllm import VLLMOptions
from wenyi_core.llm.providers.vllm import build_request_kwargs as vllm_body
from wenyi_core.llm.registry import PROVIDERS, provider_spec
from wenyi_core.llm.transport import RequestContext, ResolvedModel
from wenyi_core.llm.usage import UsageTracker

MESSAGES = [{"role": "user", "content": "translate"}]
LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")


def _context(max_tokens: int | None = 1024, recorded: list | None = None) -> RequestContext:
    def record(sample) -> None:
        if recorded is not None:
            recorded.append(sample)

    return RequestContext(
        operation="translation.body",
        profile="default/model",
        max_tokens=max_tokens,
        emit=lambda *args, **kwargs: None,
        record_usage=record,
        attempt_scope=nullcontext,
    )


# --- DeepSeek ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("level", "wire"),
    [
        ("off", None),
        ("minimal", "low"),
        ("low", "low"),
        ("medium", "high"),
        ("high", "high"),
        ("xhigh", "max"),
        ("max", "max"),
    ],
)
def test_deepseek_effort_is_normalized_to_documented_wire_values(level, wire):
    options = (
        DeepSeekOptions(thinking=False)
        if level == "off"
        else DeepSeekOptions(reasoning_effort=level)
    )
    kwargs = deepseek_body(ResolvedModel("deepseek-flash", options), MESSAGES)

    assert kwargs["extra_body"] == {
        "thinking": {"type": "disabled" if level == "off" else "enabled"}
    }
    if wire is None:
        assert "reasoning_effort" not in kwargs
    else:
        assert kwargs["reasoning_effort"] == wire


def test_deepseek_effort_helper_preserves_unknown_model_specific_values():
    assert normalize_deepseek_effort("minimal") == "low"
    assert normalize_deepseek_effort("xhigh") == "max"
    assert normalize_deepseek_effort("custom") == "custom"


# --- OpenAI -----------------------------------------------------------------------------


@pytest.mark.parametrize("level", LEVELS)
def test_openai_chat_completions_levels(level):
    options = (
        OpenAIOptions(thinking=False) if level == "off" else OpenAIOptions(reasoning_effort=level)
    )
    kwargs = openai_body(ResolvedModel("gpt", options), MESSAGES, max_tokens=100)

    assert kwargs["reasoning_effort"] == ("none" if level == "off" else level)
    assert kwargs["max_completion_tokens"] == 100
    assert "max_tokens" not in kwargs


# --- OpenRouter -------------------------------------------------------------------------


@pytest.mark.parametrize("level", LEVELS[1:])
def test_openrouter_sends_effort_for_every_supported_level(level):
    options = OpenRouterOptions(reasoning_effort=level)
    kwargs = openrouter_body(ResolvedModel("model", options), MESSAGES)
    assert kwargs["extra_body"] == {"reasoning": {"effort": level}}


def test_openrouter_disables_reasoning_explicitly():
    kwargs = openrouter_body(ResolvedModel("model", OpenRouterOptions(thinking=False)), MESSAGES)
    assert kwargs["extra_body"] == {"reasoning": {"enabled": False}}


def test_openrouter_reasoning_max_tokens_and_context_fields():
    options = OpenRouterOptions(
        reasoning_max_tokens=2000,
        reasoning_context="current_turn",
        reasoning_mode="standard",
        reasoning_exclude=True,
    )
    kwargs = openrouter_body(ResolvedModel("model", options), MESSAGES)

    assert kwargs["extra_body"] == {
        "reasoning": {
            "max_tokens": 2000,
            "context": "current_turn",
            "mode": "standard",
            "exclude": True,
        }
    }


def test_openrouter_rejects_effort_and_reasoning_max_tokens_together():
    with pytest.raises(ValidationError, match="mutually exclusive"):
        OpenRouterOptions(reasoning_effort="high", reasoning_max_tokens=2000)


def test_openrouter_route_override_rejects_existing_reasoning_max_tokens():
    control = provider_spec("openrouter").adapter_type().thinking_control
    assert control is not None
    options = OpenRouterOptions(reasoning_max_tokens=2000).model_dump()
    overridden = control.apply(options, "high")
    with pytest.raises(ValidationError, match="mutually exclusive"):
        provider_spec("openrouter").validate_model(ModelConfig(options=options), options=overridden)


# --- OrcaRouter -------------------------------------------------------------------------


@pytest.mark.parametrize("level", ("minimal", "low", "medium", "high", "max"))
def test_orcarouter_sends_its_unified_effort_field(level):
    kwargs = orcarouter_body(
        ResolvedModel("model", OrcaRouterOptions(reasoning_effort=level)), MESSAGES
    )
    assert kwargs["reasoning_effort"] == level


@pytest.mark.parametrize("level", ("off", "xhigh"))
def test_orcarouter_does_not_offer_non_universal_levels(level):
    client = OrcaRouterClient(ProviderConfig(kind="orcarouter"))
    control = client.thinking_control
    assert control is not None
    with pytest.raises(ValueError, match="not supported"):
        control.apply({}, level)


def test_orcarouter_omits_effort_when_thinking_is_disabled():
    kwargs = orcarouter_body(ResolvedModel("model", OrcaRouterOptions(thinking=False)), MESSAGES)
    assert "reasoning_effort" not in kwargs


# --- Ollama -----------------------------------------------------------------------------


def test_ollama_native_body_uses_think_and_num_predict():
    options = OllamaOptions(think="low", parameters={"temperature": 0.2})
    body = ollama_body(ResolvedModel("qwen3", options), MESSAGES, max_tokens=128)

    assert body == {
        "model": "qwen3",
        "messages": MESSAGES,
        "stream": False,
        "think": "low",
        "options": {"temperature": 0.2, "num_predict": 128},
    }


def test_ollama_off_uses_false_and_json_mode_uses_format():
    body = ollama_body(
        ResolvedModel("qwen3", OllamaOptions(think=False)),
        MESSAGES,
        json_mode=True,
    )
    assert body["think"] is False
    assert body["format"] == "json"


def test_ollama_normalizes_native_usage():
    sample = normalize_ollama_usage({"prompt_eval_count": 10, "eval_count": 5}, max_tokens=128)
    assert sample is not None
    assert (sample.prompt_tokens, sample.completion_tokens, sample.max_tokens) == (10, 5, 128)


@pytest.mark.parametrize(
    ("level", "wire"),
    [
        ("minimal", "low"),
        ("low", "low"),
        ("medium", "medium"),
        ("high", "high"),
        ("xhigh", "high"),
        ("max", "high"),
    ],
)
def test_ollama_route_levels_are_normalized(level, wire):
    control = OllamaClient.thinking_control
    assert control is not None
    applied = control.apply({}, level)
    body = ollama_body(ResolvedModel("qwen3", OllamaOptions(**applied)), MESSAGES)
    assert body["think"] == wire


# --- vLLM -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("level", "wire"),
    [
        ("off", "none"),
        ("minimal", "low"),
        ("low", "low"),
        ("medium", "medium"),
        ("high", "high"),
        ("xhigh", "high"),
        ("max", "high"),
    ],
)
def test_vllm_reasoning_effort_is_normalized(level, wire):
    options = (
        VLLMOptions(thinking=False)
        if level == "off"
        else VLLMOptions(thinking=True, reasoning_effort=level)
    )
    kwargs = vllm_body(ResolvedModel("model", options), MESSAGES)
    assert kwargs["reasoning_effort"] == wire


def test_vllm_omits_reasoning_when_the_server_should_decide():
    kwargs = vllm_body(ResolvedModel("model", VLLMOptions()), MESSAGES)
    assert "reasoning_effort" not in kwargs


def test_vllm_explicit_reasoning_effort_is_sent_without_thinking():
    kwargs = vllm_body(ResolvedModel("model", VLLMOptions(reasoning_effort="xhigh")), MESSAGES)
    assert kwargs["reasoning_effort"] == "high"


def test_vllm_explicit_chat_template_kwargs_are_forwarded():
    options = VLLMOptions(chat_template_kwargs={"enable_thinking": False})
    kwargs = vllm_body(ResolvedModel("model", options), MESSAGES)
    assert kwargs["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}


# --- Gemini -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gemini-2.5-flash", None),
        ("gemini-3-pro-preview", ("low", "high")),
        ("gemini-3.6-flash", ("minimal", "low", "medium", "high")),
        ("gemini-4-neon", ("low", "medium", "high", "xhigh")),
        ("gemini-4-carbon", ("low", "medium", "high")),
    ],
)
def test_gemini_thinking_levels_follow_the_model(model, expected):
    control = GeminiClient.route_thinking(
        ProviderConfig(kind="gemini", api_key_env="TEST_KEY"), model
    )
    assert (control.levels if control else None) == expected


def _gemini_request(model: str, options: GeminiOptions, max_tokens: int | None = 2048):
    client = GeminiClient(ProviderConfig(kind="gemini", api_key_env="TEST_KEY"))
    calls = []

    def generate_content(**kwargs):
        calls.append(kwargs["config"])
        return SimpleNamespace(
            text="ok",
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=None,
        )

    client._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    client._request(
        MESSAGES,
        ResolvedModel(model, options),
        json_mode=False,
        context=_context(max_tokens=max_tokens),
    )
    return calls[0]


def test_gemini_2_5_sends_thinking_budget():
    config = _gemini_request("gemini-2.5-flash", GeminiOptions(thinking_budget=4000))
    assert config["thinking_config"].thinking_budget == 4000
    assert config["thinking_config"].thinking_level is None


def test_gemini_3_sends_thinking_level():
    config = _gemini_request("gemini-3.6-flash", GeminiOptions(thinking_level="minimal"))
    assert config["thinking_config"].thinking_level.name.lower() == "minimal"
    assert config["thinking_config"].thinking_budget is None


@pytest.mark.parametrize(
    ("model", "options"),
    [
        ("gemini-2.5-flash", GeminiOptions(thinking_level="low")),
        ("gemini-3.6-flash", GeminiOptions(thinking_budget=4000)),
        ("gemini-4-hydrogen", GeminiOptions(thinking_budget=4000)),
    ],
)
def test_gemini_rejects_a_control_from_another_generation(model, options):
    with pytest.raises(ValueError, match="thinking_(budget|level)"):
        _gemini_request(model, options)


# --- Anthropic --------------------------------------------------------------------------


def test_anthropic_adaptive_thinking_and_effort():
    options = AnthropicOptions(thinking="adaptive", effort="medium")
    body = anthropic_body(ResolvedModel("claude", options), MESSAGES, max_tokens=4096)

    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "medium"}
    assert body["max_tokens"] == 4096
    assert body["messages"] == MESSAGES


def test_anthropic_manual_thinking_uses_budget_and_omits_sampling():
    options = AnthropicOptions(
        thinking="enabled",
        budget_tokens=2048,
        temperature=0.2,
        top_p=0.9,
    )
    body = anthropic_body(ResolvedModel("claude", options), MESSAGES, max_tokens=4096)

    assert body["thinking"] == {"type": "enabled", "budget_tokens": 2048}
    assert "output_config" not in body
    assert "temperature" not in body and "top_p" not in body


def test_anthropic_disabled_thinking():
    body = anthropic_body(
        ResolvedModel("claude", AnthropicOptions(thinking="off")),
        MESSAGES,
        max_tokens=1024,
    )
    assert body["thinking"] == {"type": "disabled"}


def test_anthropic_rejects_budget_at_or_above_max_tokens():
    options = AnthropicOptions(thinking="enabled", budget_tokens=2048)
    with pytest.raises(ValueError, match="budget_tokens lower than max_tokens"):
        anthropic_body(ResolvedModel("claude", options), MESSAGES, max_tokens=2048)


def test_anthropic_route_levels_map_to_adaptive_effort():
    control = AnthropicClient.thinking_control
    assert control is not None
    assert control.apply({"thinking": "adaptive", "effort": "high"}, "off")["thinking"] == "off"
    applied = control.apply({"thinking": "adaptive", "effort": "high"}, "minimal")
    assert (applied["thinking"], applied["effort"]) == ("adaptive", "low")
    assert control.apply({}, "max")["effort"] == "max"


def test_anthropic_normalizes_thinking_usage():
    sample = normalize_anthropic_usage(
        {
            "input_tokens": 10,
            "cache_read_input_tokens": 4,
            "cache_creation_input_tokens": 3,
            "output_tokens": 20,
            "output_tokens_details": {"thinking_tokens": 7},
        },
        max_tokens=4096,
    )
    assert sample is not None
    assert sample.prompt_tokens == 17
    assert sample.completion_tokens == 20
    assert sample.cache_hit_tokens == 4
    assert sample.cache_write_tokens == 3
    assert sample.uncached_tokens == 10
    assert sample.thinking_tokens == 7

    tracker = UsageTracker()
    tracker.record("direct", sample)
    totals = tracker.summary()["totals"]
    assert totals["thinking_tokens"] == 7
    assert totals["thinking_reported_calls"] == 1


def test_anthropic_client_posts_native_messages_and_ignores_thinking_blocks():
    client = AnthropicClient(ProviderConfig(kind="anthropic", api_key_env="TEST_KEY"))
    recorded = []
    calls = []

    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "content": [
                    {"type": "thinking", "thinking": "private reasoning"},
                    {"type": "text", "text": "translated"},
                ],
                "stop_reason": "end_turn",
                "usage": {
                    "input_tokens": 5,
                    "output_tokens": 9,
                    "output_tokens_details": {"thinking_tokens": 3},
                },
            }

    class _Client:
        def post(self, path, json):
            calls.append((path, json))
            return _Response()

    client._client = _Client()
    text = client._request(
        [{"role": "system", "content": "be careful"}, *MESSAGES],
        ResolvedModel("claude", AnthropicOptions()),
        json_mode=False,
        context=_context(max_tokens=2048, recorded=recorded),
    )

    assert text == "translated"
    assert calls[0][0] == "/v1/messages"
    assert calls[0][1]["system"] == "be careful"
    assert calls[0][1]["max_tokens"] == 2048
    assert recorded[0].thinking_tokens == 3


def test_anthropic_client_reports_truncation():
    client = AnthropicClient(ProviderConfig(kind="anthropic", api_key_env="TEST_KEY"))

    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "content": [],
                "stop_reason": "max_tokens",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }

    client._client = SimpleNamespace(post=lambda path, json: _Response())
    from wenyi_core.llm.retrying import TruncatedResponseError

    with pytest.raises(TruncatedResponseError):
        client._request(
            MESSAGES,
            ResolvedModel("claude", AnthropicOptions()),
            json_mode=False,
            context=_context(),
        )


def test_anthropic_lists_every_model_page():
    client = AnthropicClient(ProviderConfig(kind="anthropic", api_key_env="TEST_KEY"))
    calls = []
    pages = [
        {"data": [{"id": "claude-a"}], "has_more": True, "last_id": "claude-a"},
        {"data": [{"id": "claude-b"}], "has_more": False},
    ]

    class _Response:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _Client:
        def get(self, path, params):
            calls.append((path, params))
            return _Response(pages[len(calls) - 1])

    client._client = _Client()
    assert client.list_models() == ["claude-a", "claude-b"]
    assert calls == [
        ("/v1/models", {"limit": 1000}),
        ("/v1/models", {"limit": 1000, "after_id": "claude-a"}),
    ]


def test_anthropic_compatible_requires_base_url_and_keeps_messages_shape():
    with pytest.raises(ValueError, match="base_url"):
        AnthropicCompatibleClient(ProviderConfig(kind="anthropic-compatible"))

    client = AnthropicCompatibleClient(
        ProviderConfig.model_validate(
            {
                "kind": "anthropic-compatible",
                "base_url": "https://gateway.example",
                "anthropic_version": "2024-01-01",
            }
        )
    )
    assert client.anthropic_version == "2024-01-01"
    body = anthropic_body(
        ResolvedModel("claude", AnthropicOptions(thinking="adaptive", effort="high")),
        MESSAGES,
    )
    assert body["max_tokens"] == 8192
    assert body["thinking"] == {"type": "adaptive"}
    assert "messages" in body and "input" not in body


@pytest.mark.parametrize(
    "field", ["model", "messages", "system", "max_tokens", "stream", "api_key", "headers"]
)
def test_request_overrides_cannot_replace_protected_messages_fields(field):
    with pytest.raises(ValueError, match="Reserved model option"):
        provider_spec("anthropic-compatible").validate_model(
            ModelConfig(options={"request_overrides": {field: "replacement"}})
        )


def test_new_providers_are_registered():
    assert {"anthropic", "anthropic-compatible"} <= set(PROVIDERS)
    assert provider_spec("anthropic").client_class == "AnthropicClient"
    assert provider_spec("anthropic-compatible").client_class == "AnthropicCompatibleClient"
    assert provider_spec("anthropic-compatible").options_type() is AnthropicOptions

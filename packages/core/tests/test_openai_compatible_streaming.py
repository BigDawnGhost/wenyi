"""Unit tests for opt-in streaming on OpenAI-compatible providers."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest

from wenyi_core.llm.configuration import ModelConfig, ProviderConfig
from wenyi_core.llm.providers import deepseek, openai, opencode_go, openrouter
from wenyi_core.llm.providers._openai_compatible import base_request_kwargs
from wenyi_core.llm.providers.openai_compatible import (
    OpenAICompatibleClient,
    OpenAICompatibleOptions,
    build_request_kwargs,
)
from wenyi_core.llm.registry import provider_spec
from wenyi_core.llm.transport import RequestContext, ResolvedModel


def _make_client(response: Any) -> tuple[OpenAICompatibleClient, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return response

    client = OpenAICompatibleClient(
        ProviderConfig(kind="openai-compatible", base_url="https://example.test/v1")
    )
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client, calls


def _make_context(recorded: list[Any]) -> RequestContext:
    return RequestContext(
        operation="test",
        profile="test",
        max_tokens=128,
        emit=lambda *a, **kw: None,
        record_usage=recorded.append,
        attempt_scope=lambda *a, **kw: nullcontext(),
    )


def test_default_stream_is_false() -> None:
    options = OpenAICompatibleOptions()
    model = ResolvedModel(model="test-model", options=options)
    messages = [{"role": "user", "content": "hi"}]

    assert options.stream is False
    assert build_request_kwargs(model, messages)["stream"] is False
    assert base_request_kwargs("test-model", messages, json_mode=False)["stream"] is False


def test_streaming_enabled_assembles_chunks_and_usage() -> None:
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    chunks = iter(
        [
            SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello, "), finish_reason=None)],
                usage=None,
            ),
            SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="world!"), finish_reason="stop")],
                usage=None,
            ),
            SimpleNamespace(choices=[], usage=usage),
        ]
    )
    client, calls = _make_client(chunks)
    recorded: list[Any] = []
    model = ResolvedModel(model="test-model", options=OpenAICompatibleOptions(stream=True))

    result = client.generate(
        [{"role": "user", "content": "greet"}],
        model,
        json_mode=False,
        context=_make_context(recorded),
    )

    assert calls[0]["stream"] is True
    assert result == "Hello, world!"
    assert len(recorded) == 1
    assert recorded[0] is not None


def test_streaming_enabled_falls_back_to_non_stream_choices_response() -> None:
    usage = SimpleNamespace(prompt_tokens=4, completion_tokens=2, total_tokens=6)
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="non-stream"), finish_reason="stop")],
        usage=usage,
    )
    client, calls = _make_client(response)
    recorded: list[Any] = []
    model = ResolvedModel(model="test-model", options=OpenAICompatibleOptions(stream=True))

    result = client.generate(
        [{"role": "user", "content": "hi"}],
        model,
        json_mode=False,
        context=_make_context(recorded),
    )

    assert calls[0]["stream"] is True
    assert result == "non-stream"
    assert len(recorded) == 1
    assert recorded[0] is not None


def test_streaming_json_reasoning_content_fallback() -> None:
    chunks = iter(
        [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=None, reasoning_content='{"ok": '),
                        finish_reason=None,
                    )
                ],
                usage=None,
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=None, reasoning_content="true}"),
                        finish_reason="stop",
                    )
                ],
                usage=None,
            ),
        ]
    )
    client, calls = _make_client(chunks)
    recorded: list[Any] = []
    model = ResolvedModel(
        model="test-model",
        options=OpenAICompatibleOptions(
            stream=True,
            json_response_fallback="reasoning_content",
        ),
    )

    result = client.generate(
        [{"role": "user", "content": "return json"}],
        model,
        json_mode=True,
        context=_make_context(recorded),
    )

    assert calls[0]["stream"] is True
    assert result == '{"ok": true}'


@pytest.mark.parametrize(
    "kind",
    [
        "openai-compatible",
        "orcarouter",
        "ollama",
        "vllm",
        "deepseek",
        "openai",
        "openrouter",
        "opencode-go",
    ],
)
def test_validate_model_accepts_stream_for_all_openai_compatible_providers(kind: str) -> None:
    spec = provider_spec(kind)
    options = spec.validate_model(ModelConfig(options={"stream": True}))
    assert options.stream is True


def test_validate_model_rejects_stream_in_request_overrides() -> None:
    spec = provider_spec("openai-compatible")
    with pytest.raises(ValueError, match="Reserved model option: stream"):
        spec.validate_model(ModelConfig(options={"request_overrides": {"stream": True}}))


def test_validate_model_rejects_stream_in_extra_body() -> None:
    spec = provider_spec("deepseek")
    with pytest.raises(ValueError, match="Reserved model option: stream"):
        spec.validate_model(ModelConfig(options={"extra_body": {"stream": True}}))


def test_validate_model_rejects_top_level_stream_for_gemini() -> None:
    spec = provider_spec("gemini")
    with pytest.raises(ValueError, match="Reserved model option: stream"):
        spec.validate_model(ModelConfig(options={"stream": True}))


@pytest.mark.parametrize(
    ("options_cls", "builder"),
    [
        (deepseek.DeepSeekOptions, deepseek.build_request_kwargs),
        (openai.OpenAIOptions, openai.build_request_kwargs),
        (openrouter.OpenRouterOptions, openrouter.build_request_kwargs),
        (opencode_go.OpenCodeGoOptions, opencode_go.build_request_kwargs),
    ],
)
def test_provider_build_request_kwargs_forwards_stream(
    options_cls: type[Any],
    builder: Any,
) -> None:
    messages = [{"role": "user", "content": "hi"}]
    default_model = ResolvedModel(model="test-model", options=options_cls())
    stream_model = ResolvedModel(model="test-model", options=options_cls(stream=True))

    assert builder(default_model, messages)["stream"] is False
    assert builder(stream_model, messages)["stream"] is True

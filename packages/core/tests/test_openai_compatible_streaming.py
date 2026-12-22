"""Unit tests for opt-in streaming on OpenAI-compatible providers."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

from wenyi_core.llm.configuration import ProviderConfig
from wenyi_core.llm.providers._openai_compatible import base_request_kwargs
from wenyi_core.llm.providers.openai_compatible import (
    OpenAICompatibleClient,
    OpenAICompatibleOptions,
    build_request_kwargs,
)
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

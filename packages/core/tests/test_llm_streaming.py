"""Offline contracts for connections that receive completions as a stream."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx2
import pytest
import wenyi_core as wy
from openai import OpenAI
from wenyi_core.llm.configuration import LLMConfig, ProviderConfig
from wenyi_core.llm.providers._openai_compatible import OpenAICompatibleBaseClient
from wenyi_core.llm.registry import PROVIDERS, provider_spec
from wenyi_core.llm.retrying import InterruptedStreamError, TruncatedResponseError, retry_reason
from wenyi_core.llm.router import RoutedLLMClient
from wenyi_core.llm.routing import inference_snapshot

from .model_fixtures import routes_for

USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
DONE = b"data: [DONE]\n\n"


def config(*, max_retries=0, options=None, **connection) -> LLMConfig:
    return LLMConfig.model_validate(
        {
            "providers": {
                "proxy": {
                    "kind": "openai-compatible",
                    "base_url": "https://proxy.invalid/v1",
                    "max_retries": max_retries,
                    **connection,
                }
            },
            "models": {"proxy/example": {"options": options or {}}},
            "routes": routes_for("proxy/example"),
        }
    )


def event(value: dict) -> bytes:
    return b"data: " + json.dumps(value).encode() + b"\n\n"


def chunk(content=None, finish=None, **delta) -> bytes:
    choice = {"index": 0, "delta": {"content": content, **delta}, "finish_reason": finish}
    return event({"id": "1", "choices": [choice], "usage": None})


def usage_chunk() -> bytes:
    return event({"id": "1", "choices": [], "usage": USAGE})


def sse(*parts: bytes) -> httpx2.Response:
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, content=b"".join(parts)
    )


@pytest.fixture
def server(monkeypatch):
    """Answer the real SDK in memory; ``replies`` are consumed in order."""
    state = SimpleNamespace(replies=[], requests=[])

    def answer(request: httpx2.Request) -> httpx2.Response:
        state.requests.append(json.loads(request.content))
        return state.replies.pop(0)

    sdk = OpenAI(
        api_key="unused",
        base_url="https://proxy.invalid/v1",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(answer)),
    )
    monkeypatch.setattr(OpenAICompatibleBaseClient, "_ensure_client", lambda self: sdk)
    return state


def client(**settings) -> RoutedLLMClient:
    routed = RoutedLLMClient(config(**settings))
    routed.limits.wait_for_retry = lambda delay: None
    return routed


def test_stream_is_assembled_and_its_usage_is_counted(server):
    server.replies = [
        sse(chunk("Hello, "), chunk("world!"), chunk(finish="stop"), usage_chunk(), DONE)
    ]
    llm = client(stream=True)

    assert llm.complete([], operation="translation.body") == "Hello, world!"
    [request] = server.requests
    assert request["stream"] is True
    assert request["stream_options"] == {"include_usage": True}
    totals = llm.usage_summary()["totals"]
    assert (totals["calls"], totals["total_tokens"]) == (1, 15)


def test_requests_do_not_stream_by_default(server):
    choice = {"index": 0, "message": {"content": "Hello"}, "finish_reason": "stop"}
    server.replies = [httpx2.Response(200, json={"id": "1", "choices": [choice]})]

    assert client().complete([], operation="translation.body") == "Hello"
    [request] = server.requests
    assert request["stream"] is False
    assert "stream_options" not in request


def test_gateway_that_ignores_streaming_still_answers(server):
    choice = {"index": 0, "message": {"content": "Hello"}, "finish_reason": "stop"}
    server.replies = [httpx2.Response(200, json={"id": "1", "choices": [choice], "usage": USAGE})]
    llm = client(stream=True)

    assert llm.complete([], operation="translation.body") == "Hello"
    assert llm.usage_summary()["totals"]["total_tokens"] == 15


@pytest.mark.parametrize(
    "ending",
    [
        pytest.param(b"", id="closed"),
        pytest.param(DONE, id="done-without-finish"),
        pytest.param(
            event({"error": {"message": "overloaded", "code": "server_error"}}), id="error"
        ),
    ],
)
def test_interrupted_stream_is_retried_instead_of_returned(server, ending):
    server.replies = [
        sse(chunk("Hello, wor"), ending),
        sse(chunk("Hello, world!"), chunk(finish="stop"), DONE),
    ]

    result = client(stream=True, max_retries=1).complete([], operation="translation.body")
    assert result == "Hello, world!"
    assert len(server.requests) == 2


def test_interrupted_stream_fails_once_retries_are_exhausted(server):
    server.replies = [sse(chunk("Hello, wor"))]

    with pytest.raises(InterruptedStreamError) as caught:
        client(stream=True).complete([], operation="translation.body")
    assert retry_reason(caught.value) == "connection"


@pytest.mark.parametrize(
    ("parts", "status"),
    [
        pytest.param([], "invalid_api_key", id="rejected-before-generation"),
        pytest.param([chunk("Hello")], 400, id="permanent-status"),
    ],
)
def test_permanent_stream_errors_are_not_retried(server, parts, status):
    server.replies = [sse(*parts, event({"error": {"message": "no", "code": status}}))]

    with pytest.raises(Exception, match="no"):
        client(stream=True, max_retries=2).complete([], operation="translation.body")
    assert len(server.requests) == 1


def test_streamed_reply_at_the_token_limit_is_truncated(server):
    server.replies = [sse(chunk("Hello, wor"), chunk(finish="length"), usage_chunk(), DONE)]
    llm = client(stream=True)

    with pytest.raises(TruncatedResponseError):
        llm.complete([], operation="translation.body")
    assert llm.usage_summary()["totals"]["total_tokens"] == 15


def test_streamed_reasoning_serves_as_the_configured_json_fallback(server):
    server.replies = [
        sse(
            chunk(reasoning_content='{"ok": '),
            chunk(reasoning_content="true}"),
            chunk(finish="stop"),
            DONE,
        )
    ]
    llm = client(stream=True, options={"json_response_fallback": "reasoning_content"})

    assert llm.complete_json([], operation="translation.body") == {"ok": True}


@pytest.mark.parametrize("kind", sorted(PROVIDERS))
def test_only_openai_compatible_adapters_accept_stream(kind):
    connection = ProviderConfig(kind=kind, base_url="https://proxy.invalid/v1", stream=True)
    if issubclass(provider_spec(kind).adapter_type(), OpenAICompatibleBaseClient):
        provider_spec(kind).validate_connection(connection)
    else:
        with pytest.raises(ValueError, match="does not support stream"):
            provider_spec(kind).validate_connection(connection)


def test_streaming_does_not_change_cache_identities():
    plain, streaming = config(), config(stream=True)

    operations = ("translation.body", "review.scan")
    assert inference_snapshot(plain, operations) == inference_snapshot(streaming, operations)
    # Saved settings and records keep the whole dump, so an unused setting must not appear in it.
    assert "stream" not in plain.model_dump(mode="json")["providers"]["proxy"]
    assert "stream" not in config(stream=False).model_dump(mode="json")["providers"]["proxy"]
    assert LLMConfig.model_validate(streaming.model_dump()).providers["proxy"].stream is True


def test_python_models_can_stream():
    model = wy.Model("openai-compatible/example", base_url="https://proxy.invalid/v1", stream=True)
    engine = wy.Engine(model, "en", "zh")
    assert isinstance(engine.llm, RoutedLLMClient)
    [provider] = engine.llm.config.providers.values()
    assert provider.stream is True
    with pytest.raises(ValueError, match="stream has no effect"):
        wy.Model("mine/model", call=lambda messages, name: "text", stream=True)

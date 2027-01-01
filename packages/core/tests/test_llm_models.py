"""Offline contracts for listing a connection's models through injected SDK clients."""

from __future__ import annotations

from types import SimpleNamespace

import httpx2
import pytest
from openai import APIConnectionError, APIStatusError
from wenyi_core.llm.configuration import ProviderConfig
from wenyi_core.llm.models import MAX_LISTED_MODELS, list_connection_models
from wenyi_core.llm.providers._openai_compatible import OpenAICompatibleBaseClient
from wenyi_core.llm.providers.gemini import GeminiClient

SECRET = "fake-listing-secret-not-a-real-key"


def _status_error(status: int) -> APIStatusError:
    request = httpx2.Request(
        "GET", "https://example.invalid/models", headers={"Authorization": f"Bearer {SECRET}"}
    )
    return APIStatusError(
        f"Bearer {SECRET}", response=httpx2.Response(status, request=request), body={"k": SECRET}
    )


@pytest.fixture
def sdk(monkeypatch):
    """Replace the OpenAI SDK client; ``state.listing`` is a list of ids or an exception."""
    state = SimpleNamespace(listing=["b-model", "a-model"], clients=[], calls=0)

    def listing():
        state.calls += 1
        if isinstance(state.listing, Exception):
            raise state.listing
        page = SimpleNamespace(data=[SimpleNamespace(id=name) for name in state.listing])
        return SimpleNamespace(iter_pages=lambda: [page])

    def ensure(self):
        state.clients.append(
            {"key": self.api_key(), "timeout": self.cfg.timeout, "retries": self.cfg.max_retries}
        )
        self.validate_credentials()
        return SimpleNamespace(models=SimpleNamespace(list=listing))

    monkeypatch.setattr(OpenAICompatibleBaseClient, "_ensure_client", ensure)
    return state


def _connection(**extra) -> ProviderConfig:
    return ProviderConfig(kind="openai", api_key_env="LIST_KEY", **extra)


def test_lists_sorted_unique_models_with_one_unretried_request(sdk, monkeypatch):
    monkeypatch.setenv("LIST_KEY", SECRET)
    sdk.listing = ["b-model", "a-model", "b-model", " ", "c-model"]
    result = list_connection_models(_connection(timeout=600, max_retries=4), timeout=5)
    assert result.ok
    assert result.models == ("a-model", "b-model", "c-model")
    assert sdk.calls == 1
    assert sdk.clients == [{"key": SECRET, "timeout": 5, "retries": 0}]


def test_injected_credential_overrides_environment(sdk, monkeypatch):
    monkeypatch.setenv("LIST_KEY", "environment-value")
    result = list_connection_models(_connection(), credential="typed-key", use_credential=True)
    assert result.ok
    assert sdk.clients[0]["key"] == "typed-key"


def test_missing_credential_skips_the_request(sdk, monkeypatch):
    monkeypatch.delenv("LIST_KEY", raising=False)
    result = list_connection_models(_connection())
    assert (result.ok, result.category) == (False, "missing_credential")
    assert "LIST_KEY" in result.message
    assert sdk.calls == 0
    injected = list_connection_models(_connection(), credential=None, use_credential=True)
    assert injected.category == "missing_credential"


@pytest.mark.parametrize(
    ("status", "category"),
    [
        (401, "authentication_failed"),
        (404, "model_or_endpoint_not_found"),
        (503, "provider_unavailable"),
    ],
)
def test_http_failures_are_classified_without_leaking_secrets(sdk, monkeypatch, status, category):
    monkeypatch.setenv("LIST_KEY", SECRET)
    sdk.listing = _status_error(status)
    result = list_connection_models(_connection())
    assert (result.ok, result.category, result.status_code) == (False, category, status)
    assert SECRET not in str(result.describe())
    assert sdk.calls == 1


def test_connection_errors_are_reported(sdk, monkeypatch):
    monkeypatch.setenv("LIST_KEY", SECRET)
    sdk.listing = APIConnectionError(request=httpx2.Request("GET", "https://example.invalid"))
    assert list_connection_models(_connection()).category == "connection_failed"


def test_listing_is_bounded(sdk, monkeypatch):
    monkeypatch.setenv("LIST_KEY", SECRET)
    sdk.listing = [f"m{index:05d}" for index in range(MAX_LISTED_MODELS + 10)]
    assert len(list_connection_models(_connection()).models) == MAX_LISTED_MODELS


def test_unsupported_adapters_report_a_category():
    from wenyi_core.llm.providers.fake import FakeProvider
    from wenyi_core.llm.transport import ProviderAdapter

    assert list_connection_models(ProviderConfig(kind="fake")).models == ("fake",)
    original = FakeProvider.list_models
    try:
        FakeProvider.list_models = ProviderAdapter.list_models
        result = list_connection_models(ProviderConfig(kind="fake"))
    finally:
        FakeProvider.list_models = original
    assert (result.ok, result.category) == (False, "unsupported")


def test_gemini_keeps_generation_models_without_prefix(monkeypatch):
    items = [
        SimpleNamespace(name="models/gemini-a", supported_actions=["generateContent"]),
        SimpleNamespace(name="models/embedding", supported_actions=["embedContent"]),
        SimpleNamespace(name="models/gemini-b", supported_actions=None),
    ]
    monkeypatch.setattr(
        GeminiClient,
        "_ensure_client",
        lambda self: SimpleNamespace(models=SimpleNamespace(list=lambda: items)),
    )
    result = list_connection_models(
        ProviderConfig(kind="gemini"), credential="fake-gemini", use_credential=True
    )
    assert result.models == ("gemini-a", "gemini-b")


def test_gemini_reports_a_rejected_key_as_an_authentication_failure(monkeypatch):
    from google.genai.errors import ClientError

    def rejected(reason):
        def listing():
            raise ClientError(
                400,
                {
                    "error": {
                        "code": 400,
                        "message": f"rejected {SECRET}",
                        "status": "INVALID_ARGUMENT",
                        "details": [{"reason": reason}],
                    }
                },
            )

        return lambda self: SimpleNamespace(models=SimpleNamespace(list=listing))

    connection = ProviderConfig(kind="gemini")
    monkeypatch.setattr(GeminiClient, "_ensure_client", rejected("API_KEY_INVALID"))
    result = list_connection_models(connection, credential=SECRET, use_credential=True)
    assert (result.category, result.status_code) == ("authentication_failed", 401)
    assert SECRET not in str(result.describe())
    # Any other bad request says nothing about the key.
    monkeypatch.setattr(GeminiClient, "_ensure_client", rejected("FIELD_INVALID"))
    result = list_connection_models(connection, credential=SECRET, use_credential=True)
    assert (result.category, result.status_code) == ("invalid_request", 400)


def _mock_openai(monkeypatch, respond):
    """Use the real SDK to decode the gateway's response."""
    import openai

    real = openai.OpenAI
    monkeypatch.setattr(
        openai,
        "OpenAI",
        lambda **options: real(
            **options, http_client=httpx2.Client(transport=httpx2.MockTransport(respond))
        ),
    )


@pytest.mark.parametrize(
    ("status", "paths", "expected"),
    [
        (200, ["/api/v1/models/user"], (True, "ok", ("a/one", "b/two"))),
        # The public list would accept this key, so it must never be consulted.
        (401, ["/api/v1/models/user"], (False, "authentication_failed", ())),
        (404, ["/api/v1/models/user", "/api/v1/models"], (True, "ok", ("public/model",))),
    ],
)
def test_openrouter_lists_through_the_endpoint_that_checks_the_key(
    monkeypatch, status, paths, expected
):
    requested = []

    def respond(request):
        requested.append(request.url.path)
        assert request.headers["Authorization"] == f"Bearer {SECRET}"
        if request.url.path.endswith("/user"):
            return httpx2.Response(status, json={"data": [{"id": "b/two"}, {"id": "a/one"}]})
        return httpx2.Response(
            200, json={"object": "list", "data": [{"id": "public/model", "object": "model"}]}
        )

    _mock_openai(monkeypatch, respond)
    result = list_connection_models(
        ProviderConfig(kind="openrouter"), credential=SECRET, use_credential=True
    )
    assert (result.ok, result.category, result.models) == expected
    assert requested == paths


@pytest.mark.parametrize("kind", ["openrouter", "openai-compatible"])
@pytest.mark.parametrize(
    ("error", "data", "expected"),
    [
        ({"code": 401, "message": SECRET}, [], (False, "authentication_failed", 401)),
        ({"code": 401}, None, (False, "authentication_failed", 401)),
        ({"code": "invalid_api_key"}, None, (False, "authentication_failed", 401)),
        ({"code": "429", "message": SECRET}, [{"id": "stale"}], (False, "rate_limited", 429)),
        ({"message": SECRET}, [], (False, "unknown_error", None)),
        ({}, [{"id": "stale"}], (False, "unknown_error", None)),
        (None, [], (True, "ok", None)),
        (False, [], (True, "ok", None)),
    ],
)
def test_model_listing_checks_errors_before_data(monkeypatch, kind, error, data, expected):
    requested = []

    def respond(request):
        requested.append(request.url.path)
        body = {"error": error}
        if data is not None:
            body.update(object="list", data=data)
        return httpx2.Response(200, json=body)

    _mock_openai(monkeypatch, respond)
    result = list_connection_models(
        ProviderConfig(kind=kind, base_url="https://example.invalid/v1"),
        credential=SECRET,
        use_credential=True,
    )
    assert (result.ok, result.category, result.status_code) == expected
    assert result.models == ()
    assert SECRET not in str(result.describe())
    assert requested == ["/v1/models/user" if kind == "openrouter" else "/v1/models"]


def test_xindu_lists_models_only_with_its_own_key(monkeypatch):
    requested = []

    def respond(request):
        requested.append(str(request.url))
        assert request.headers["Authorization"] == f"Bearer {SECRET}"
        return httpx2.Response(200, json={"object": "list", "data": [{"id": "gpt-6.3-astra"}]})

    _mock_openai(monkeypatch, respond)
    connection = ProviderConfig(kind="xindu")
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    monkeypatch.setenv("XINDU_API_KEY", " ")
    assert list_connection_models(connection).category == "missing_credential"
    monkeypatch.setenv("XINDU_API_KEY", SECRET)
    empty = list_connection_models(connection, credential="", use_credential=True)
    assert empty.category == "missing_credential"
    assert requested == []
    assert list_connection_models(connection).models == ("gpt-6.3-astra",)
    assert requested == ["https://xindu.xyz/v1/models"]


def test_invalid_timeout_and_control_characters_are_rejected():
    with pytest.raises(ValueError, match="Timeout"):
        list_connection_models(_connection(), timeout=0)
    with pytest.raises(ValueError, match="control characters"):
        list_connection_models(_connection(), credential="bad\nkey", use_credential=True)

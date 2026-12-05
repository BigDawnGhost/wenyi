"""Offline contracts for registered operations and immutable model routing."""

from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError
from wenyi_core.config import Config
from wenyi_core.llm.configuration import LLMConfig
from wenyi_core.llm.limits import RequestCancelled, RequestLimits, RequestStopped
from wenyi_core.llm.operations import (
    KNOWN_OPERATION_FLAGS,
    OPERATIONS,
    OperationSpec,
    register_operations,
)
from wenyi_core.llm.providers.fake import FakeProvider
from wenyi_core.llm.registry import PROVIDERS
from wenyi_core.llm.router import RoutedLLMClient
from wenyi_core.llm.routing import inference_snapshot, resolve_routes
from wenyi_core.llm.usage import UsageSample

from .model_fixtures import routes_for


def _graph(*, model="a/first", routes=None, **extra):
    return LLMConfig.model_validate(
        {
            "providers": {
                "a": {"kind": "fake", "max_retries": 0, "max_concurrency": 1},
                "b": {"kind": "fake", "base_url": "https://other.invalid", "max_retries": 0},
            },
            "models": {
                "a/first": {"max_output_tokens": 128},
                "b/second": {"max_output_tokens": 256},
            },
            "routes": routes_for(
                model,
                {"review.scan": {"model": "b/second"}, "annotation.align": {"model": "b/second"}}
                if routes is None
                else routes,
            ),
            **extra,
        }
    )


@pytest.mark.parametrize(
    "override, message",
    [
        ({"tiers": {"strong": "one", "cheap": "two", "fast": "one"}}, "Extra inputs"),
        ({"default_model": "a/first"}, "Extra inputs"),
        ({"models": {"missing/x": {}}}, "unknown connection"),
        ({"models": {"a/": {}}}, "Expected connection/model"),
        ({"models": {"alias": {"provider": "a", "model": "first"}}}, "Expected connection/model"),
        ({"routes": {"translation.body": {"tier": "strong"}}}, "Extra inputs"),
        ({"routes": {"translation.body": {}}}, "Field required"),
        ({"routes": {"translation.body": {"model": "a/missing"}}}, "unknown model"),
        (
            {"routes": {"translation.body": {"model": "a/first", "fallbacks": ["a/first"]}}},
            "duplicate",
        ),
        (
            {"routes": {"review.verify": {"model": "a/first", "fallbacks": ["b/second"]}}},
            "resumable",
        ),
        ({"providers": {"a": {"kind": "fake", "api_key": "forbidden"}}}, "Extra inputs"),
        (
            {
                "providers": {
                    "a": {"kind": "fake", "base_url": "https://user:password@example.invalid"}
                }
            },
            "credentials",
        ),
        (
            {"providers": {"a": {"kind": "fake", "api_key_env": "not an env name"}}},
            "environment variable",
        ),
    ],
)
def test_invalid_graphs_fail_offline(override, message):
    with pytest.raises(ValueError, match=message):
        _graph(**override)


def test_same_remote_name_on_different_connections_is_independently_routable():
    config = _graph(
        models={"a/org/chat:v2": {}, "b/org/chat:v2": {}},
        model="a/org/chat:v2",
        routes={"translation.body": {"model": "b/org/chat:v2", "fallbacks": ["a/org/chat:v2"]}},
    )
    routes = resolve_routes(config)
    assert (routes["translation.body"].provider, routes["translation.body"].model) == (
        "b",
        "org/chat:v2",
    )
    assert routes["translation.body"].fallbacks == ("a/org/chat:v2",)
    assert routes["review.scan"].provider == "a"


def test_explicit_registry_requires_all_operation_routes():
    raw = _graph().model_dump()
    del raw["routes"]["autofix.verify"]
    with pytest.raises(ValueError, match=r"autofix\.verify"):
        LLMConfig.model_validate(raw)


@pytest.mark.parametrize(
    "specs, message",
    [
        ([OperationSpec("x.a", "a"), OperationSpec("x.a", "b")], "Duplicate"),
        ([OperationSpec("x.a", "a", protocol_version=0)], "protocol version"),
        ([OperationSpec("x.a", "a", flags=("review_autofixs",))], "Unknown operation flag"),
    ],
)
def test_registration_rejects_ambiguous_defaults(specs, message):
    with pytest.raises(ValueError, match=message):
        register_operations(specs)


def test_registered_operations_only_declare_known_flags():
    for spec in OPERATIONS.values():
        assert set(spec.flags) <= KNOWN_OPERATION_FLAGS


def test_registration_is_immutable_and_accepts_new_operations():
    specs = register_operations([OperationSpec("context.retrieve", "Retrieve context")])
    assert specs["context.retrieve"].id == "context.retrieve"
    with pytest.raises(TypeError):
        # Deliberately attempt an unsupported mutation to test runtime immutability.
        cast(dict[str, OperationSpec], specs)["other.operation"] = specs["context.retrieve"]


@pytest.mark.parametrize("field", ["api_key", "extra_headers", "maxTokens", "http_options"])
def test_raw_extensions_cannot_override_transport_or_reveal_secrets(field):
    with pytest.raises(ValueError) as caught:
        LLMConfig.model_validate(
            {
                "preset": "deepseek",
                "models": {
                    "deepseek/m": {
                        "options": {"extra_body": {field: "secret-value-must-not-appear"}},
                    }
                },
            }
        )
    assert "secret-value-must-not-appear" not in str(caught.value)


def test_invalid_credentials_field_is_redacted_and_empty_list_is_not_a_preset():
    with pytest.raises(ValueError) as caught:
        LLMConfig.model_validate(
            {
                "preset": "fake",
                "providers": {"fake": {"kind": "fake", "api_key": "secret-value-must-not-appear"}},
            }
        )
    assert "secret-value-must-not-appear" not in str(caught.value)
    with pytest.raises(ValueError):
        Config.from_dict({"llm": []})


def test_native_and_compatible_adapters_can_run_together():
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace as NS

    config = LLMConfig.model_validate(
        {
            "preset": "deepseek",
            "providers": {"native": {"kind": "gemini"}},
            "models": {
                "native/native-editor": {
                    "max_output_tokens": 2000,
                }
            },
            "routes": {"polish.body": {"model": "native/native-editor"}},
        }
    )
    client = RoutedLLMClient(config)
    requests = {}

    def compatible(**kwargs):
        requests["compatible"] = kwargs
        return NS(
            choices=[NS(message=NS(content="translation"))],
            usage=NS(prompt_tokens=7, completion_tokens=3, total_tokens=10),
        )

    def native(**kwargs):
        requests["native"] = kwargs
        return NS(
            text="polished",
            candidates=[NS(finish_reason="STOP")],
            usage_metadata=NS(
                prompt_token_count=15, candidates_token_count=5, total_token_count=20
            ),
        )

    client.adapter("deepseek")._client = NS(chat=NS(completions=NS(create=compatible)))
    client.adapter("native")._client = NS(models=NS(generate_content=native))
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(
            client.complete, [{"role": "user", "content": "source"}], operation="translation.body"
        )
        second = pool.submit(
            client.complete, [{"role": "user", "content": "draft"}], operation="polish.body"
        )
        assert (first.result(), second.result()) == ("translation", "polished")
    assert requests["compatible"]["model"] == "deepseek-flash"
    assert requests["native"]["model"] == "native-editor"
    assert requests["native"]["config"]["max_output_tokens"] == 2000
    assert "reasoning_effort" not in requests["native"]["config"]
    assert client.usage_summary()["totals"]["total_tokens"] == 30
    assert len(client.usage_summary()["by_provider"]) == 2


def test_all_model_call_sites_use_operations():
    import ast
    from pathlib import Path

    from wenyi_core.llm.operations import OPERATIONS

    root = Path(__file__).parents[1] / "wenyi_core"
    literal_operations = set()
    for directory in ("steps", "pipeline", "glossary"):
        for path in (root / directory).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr not in {
                    "complete",
                    "complete_json",
                    "_ask_text",
                    "_ask_json",
                    "_ask_json_messages",
                    "_complete_json_turn",
                }:
                    continue
                keywords = {item.arg: item.value for item in node.keywords}
                assert "operation" in keywords, path
                assert not {"tier", "stage"}.intersection(keywords), path
                if isinstance(keywords["operation"], ast.Constant):
                    operation = keywords["operation"].value
                    assert operation in OPERATIONS, path
                    literal_operations.add(operation)
    assert {
        "translation.body",
        "translation.title",
        "synopsis.chapter",
        "synopsis.book",
        "glossary.extract",
        "glossary.align_history",
    } <= literal_operations


def test_concurrent_connections_share_usage_without_mixing_requests(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    client = RoutedLLMClient(_graph())
    barrier = Barrier(2)
    seen = []

    def request(adapter, messages, model, *, json_mode, context):
        barrier.wait(timeout=2)
        seen.append((adapter.cfg.base_url, model.model, context.operation, context.max_tokens))
        context.record_usage(UsageSample(prompt_tokens=7, completion_tokens=3, total_tokens=10))
        messages[0]["content"] = "transport mutation"
        return model.model

    monkeypatch.setattr(FakeProvider, "_request", request)
    messages = [{"role": "user", "content": "original"}]
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(client.complete, messages, operation="translation.body")
        second = pool.submit(client.complete, messages, operation="review.scan")
        assert (first.result(), second.result()) == ("first", "second")
    assert messages[0]["content"] == "original"
    assert sorted(seen, key=lambda row: row[1]) == [
        (None, "first", "translation.body", 128),
        ("https://other.invalid", "second", "review.scan", 256),
    ]
    summary = client.usage_summary()
    assert summary["totals"]["calls"] == 2
    for group in ("by_stage", "by_provider", "by_model", "by_tier"):
        assert sum(row["total_tokens"] for row in summary[group].values()) == 20
    assert client.adapter("a") is client.adapter("a")


def test_router_freezes_original_config_and_direct_selection(monkeypatch):
    config = _graph(routes={"translation.body": {"model": "b/second"}})
    client = RoutedLLMClient(config)
    config.models.clear()
    monkeypatch.setattr(FakeProvider, "_request", lambda self, messages, model, **kw: model.model)
    assert client.complete([], operation="translation.body") == "second"
    assert client.routes["translation.body"].profile == "b/second"
    with pytest.raises(ValueError, match="Unknown model operation"):
        client.complete([], operation="translation.typo")


def test_dynamic_output_hint_respects_explicit_profile_cap(monkeypatch):
    client = RoutedLLMClient(_graph())
    requested = []

    def request(self, messages, model, *, json_mode, context):
        requested.append(context.max_tokens)
        return "ok"

    monkeypatch.setattr(FakeProvider, "_request", request)
    client.complete([], operation="annotation.align", max_tokens=999)
    assert client.routes["annotation.align"].max_output_tokens == 256
    assert requested == [256]
    config = Config.from_dict({"llm": {"preset": "deepseek"}})
    assert resolve_routes(config.llm)["synopsis.chapter"].max_output_tokens is None
    # Output caps are provider-owned now; thinking mode no longer forces a 4096 floor.
    limited = Config.from_dict(
        {
            "llm": {
                "preset": "deepseek",
                "models": {
                    "deepseek/x": {
                        "max_output_tokens": 600,
                    }
                },
            }
        }
    )
    assert limited.llm.models["deepseek/x"].max_output_tokens == 600


@pytest.mark.parametrize("thinking", [False, True])
def test_summary_uses_provider_defaults_and_respects_explicit_profile_limits(thinking):
    config = Config.from_dict(
        {
            "llm": {
                "preset": "deepseek",
                "models": {
                    "deepseek/deepseek-flash": {
                        "options": {"thinking": thinking},
                    }
                },
            }
        }
    )
    for operation in ("synopsis.chapter", "synopsis.book"):
        assert resolve_routes(config.llm)[operation].max_output_tokens is None
    raw = config.llm.model_dump()
    raw["models"]["deepseek/deepseek-flash"]["max_output_tokens"] = 4096
    limited = LLMConfig.model_validate(raw)
    for operation in ("synopsis.chapter", "synopsis.book"):
        assert resolve_routes(limited)[operation].max_output_tokens == 4096


@pytest.mark.parametrize("kind", sorted(set(PROVIDERS) - {"fake"}))
@pytest.mark.parametrize("explicit", [None, 16384])
def test_workflow_wire_limits_match_profile_or_provider_defaults(kind, explicit):
    config = LLMConfig.model_validate(
        {
            "providers": {"remote": {"kind": kind, "base_url": "https://offline.invalid"}},
            "models": {
                "remote/test-model": {
                    "max_output_tokens": explicit,
                }
            },
            "routes": routes_for("remote/test-model"),
        }
    )
    client = RoutedLLMClient(config)
    # Messages API requires max_tokens, so Anthropic supplies a provider default.
    expected_limit = (
        explicit if explicit is not None else (8192 if kind.startswith("anthropic") else None)
    )
    assert all(route.max_output_tokens == expected_limit for route in client.routes.values())
    requests = []
    events = []
    client.set_event_sink(lambda event, **data: events.append(data))

    def request(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")],
            text="ok",
            candidates=[SimpleNamespace(finish_reason="STOP")],
        )

    class _Response:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def http_post(path, json):
        requests.append(json)
        if kind == "ollama":
            return _Response({"message": {"content": "ok"}, "done_reason": "stop"})
        return _Response(
            {
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        )

    client.adapter("remote")._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=request)),
        models=SimpleNamespace(generate_content=request),
        post=http_post,
    )
    for operation in ("synopsis.chapter", "synopsis.book", "annotation.align"):
        assert client.complete([{"role": "user", "content": "source"}], operation=operation) == "ok"
    assert len(requests) == 3
    for kwargs in requests:
        if kind == "gemini":
            payload, key = kwargs["config"], "max_output_tokens"
        elif kind == "openai":
            payload, key = kwargs, "max_completion_tokens"
        elif kind == "ollama":
            payload, key = kwargs.get("options", {}), "num_predict"
        else:
            payload, key = kwargs, "max_tokens"
        if expected_limit is None:
            assert key not in payload
        else:
            assert payload[key] == expected_limit
    assert events
    assert all(event["max_output_tokens"] == expected_limit for event in events)


def test_retry_releases_permit_and_records_every_returned_usage(monkeypatch):
    from wenyi_core.llm.retrying import EmptyResponseError

    config = _graph()
    raw = config.model_dump()
    raw["providers"]["a"]["max_retries"] = 1
    client = RoutedLLMClient(LLMConfig.model_validate(raw))
    events = []
    client.set_event_sink(lambda event, **data: events.append({"event": event, **data}))
    calls = []

    def request(self, messages, model, *, json_mode, context):
        calls.append(model.model)
        context.record_usage(UsageSample(prompt_tokens=2, completion_tokens=1, total_tokens=3))
        if len(calls) == 1:
            raise EmptyResponseError("empty")
        return "ok"

    def wait(delay):
        assert client.limits._active["a"] == 0

    monkeypatch.setattr(FakeProvider, "_request", request)
    monkeypatch.setattr(client.limits, "wait_for_retry", wait)
    assert client.complete([], operation="translation.body") == "ok"
    assert client.usage_summary()["totals"]["total_tokens"] == 6
    starts = [row for row in events if row["event"] == "llm_request_started"]
    assert [row["attempt"] for row in starts] == [1, 2]
    assert len({row["call_id"] for row in events}) == 1
    assert all(row["model"] == "first" and row["operation"] == "translation.body" for row in events)


def test_only_explicit_stateless_failover_is_used(monkeypatch):
    config = _graph(routes={"translation.body": {"model": "a/first", "fallbacks": ["b/second"]}})
    client = RoutedLLMClient(config)
    calls = []

    def request(self, messages, model, **kw):
        calls.append(model.model)
        if model.model == "first":
            raise TimeoutError
        return "fallback"

    monkeypatch.setattr(FakeProvider, "_request", request)
    assert client.complete([], operation="translation.body") == "fallback"
    assert calls == ["first", "second"]
    calls.clear()
    with pytest.raises(TimeoutError):
        client.complete([], operation="polish.body")
    assert calls == ["first"]


class _ProviderDeniedError(Exception):
    status_code = 401


@pytest.mark.parametrize(
    "error", [_ProviderDeniedError, ValueError], ids=["http-401", "local-value-error"]
)
def test_non_retryable_errors_neither_retry_nor_fail_over(monkeypatch, error):
    config = _graph(routes={"translation.body": {"model": "a/first", "fallbacks": ["b/second"]}})
    client = RoutedLLMClient(config)
    calls = []

    def request(self, messages, model, **kw):
        calls.append(model.model)
        raise error("denied")

    monkeypatch.setattr(FakeProvider, "_request", request)
    with pytest.raises(error):
        client.complete([], operation="translation.body")
    assert calls == ["first"]


def test_token_preflight_checks_fallback_caps():
    raw = _graph(
        routes={"translation.body": {"model": "a/first", "fallbacks": ["b/second"]}},
        budget={"max_tokens": 10000},
    ).model_dump()
    raw["models"]["b/second"]["max_output_tokens"] = None
    client = RoutedLLMClient(LLMConfig.model_validate(raw))
    with pytest.raises(ValueError, match="max_output_tokens"):
        client.validate_credentials(("translation.body",))


def test_http402_emits_one_safe_failure_without_retry_or_fallback(monkeypatch, caplog):
    import json

    import httpx2
    from openai import APIStatusError
    from wenyi_core.llm.retrying import is_retryable_provider_error

    raw = _graph(
        routes={"translation.body": {"model": "a/first", "fallbacks": ["b/second"]}}
    ).model_dump()
    raw["providers"]["a"]["max_retries"] = 3
    client = RoutedLLMClient(LLMConfig.model_validate(raw))
    events = []
    calls = []
    client.set_event_sink(lambda event, **data: events.append({"event": event, **data}))
    error = APIStatusError(
        "PRIVATE_PLACEHOLDER",
        response=httpx2.Response(402, request=httpx2.Request("POST", "https://example.invalid")),
        body={"prompt": "PRIVATE_PLACEHOLDER", "api_key": "PRIVATE_PLACEHOLDER"},
    )

    def request(self, messages, model, **kwargs):
        calls.append(model.model)
        raise error

    monkeypatch.setattr(FakeProvider, "_request", request)
    assert not is_retryable_provider_error(error)
    with pytest.raises(APIStatusError) as caught:
        client.complete([], operation="translation.body")
    assert caught.value is error
    assert calls == ["first"]
    failures = [row for row in events if row["event"] == "llm_request_failed"]
    assert len(failures) == 1
    failure = failures[0]
    assert failure["status_code"] == 402
    assert failure["error_category"] == "insufficient_balance"
    assert failure["error_type"] == "APIStatusError"
    assert "Recharge" in failure["error_message"]
    assert failure["operation"] == "translation.body"
    assert failure["model"] == "first"
    assert failure["provider"] == "fake"
    assert len({row["call_id"] for row in events}) == 1
    assert not any(row["event"] == "llm_retry_wait" for row in events)
    assert "PRIVATE_PLACEHOLDER" not in json.dumps(events) + "\n".join(caplog.messages)


def test_shared_quota_across_aliases_and_usage_releases_reservations():
    raw = _graph(
        quotas={"account": {"requests_per_minute": 1}}, budget={"max_tokens": 1000}
    ).model_dump()
    for connection in raw["providers"].values():
        connection["quota_group"] = "account"
    now = [0.0]
    limits = RequestLimits(LLMConfig.model_validate(raw), clock=lambda: now[0])
    with limits.attempt("a", 900, lambda *a, **k: None) as reservation:
        reservation.actual_tokens = 10
    reasons = []

    def advance(event, **data):
        reasons.append(data["reason"])
        now[0] = 61

    with limits.attempt("b", 900, advance):
        pass
    assert reasons == ["requests_per_minute"]
    assert limits.reserved_tokens == 910


def test_operations_share_connection_concurrency(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    client = RoutedLLMClient(_graph())
    started, waiting, release = Event(), Event(), Event()
    calls = []
    client.set_event_sink(
        lambda event, **data: waiting.set() if event == "llm_request_waiting" else None
    )

    def request(self, messages, model, **kwargs):
        calls.append(model.model)
        started.set()
        assert release.wait(2)
        return "ok"

    monkeypatch.setattr(FakeProvider, "_request", request)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(client.complete, [], operation="translation.body")
        try:
            assert started.wait(2)
            second = pool.submit(client.complete, [], operation="polish.body")
            assert waiting.wait(2)
            assert len(calls) == 1
        finally:
            release.set()
        assert first.result(timeout=2) == second.result(timeout=2) == "ok"
    assert len(calls) == 2


def test_tpm_waits_for_the_shared_account_window():
    raw = _graph(quotas={"account": {"tokens_per_minute": 100}}).model_dump()
    for connection in raw["providers"].values():
        connection["quota_group"] = "account"
    now = [0.0]
    limits = RequestLimits(LLMConfig.model_validate(raw), clock=lambda: now[0])
    with limits.attempt("a", 80, lambda *args, **kwargs: None):
        pass
    reasons = []

    def advance(event, **data):
        reasons.append(data["reason"])
        now[0] = 61

    with limits.attempt("b", 30, advance):
        pass
    assert reasons == ["tokens_per_minute"]


def test_request_budget_deadline_and_cancel_stop_before_fallback(monkeypatch):
    client = RoutedLLMClient(_graph(budget={"max_requests": 1}))
    client.complete([], operation="translation.body")
    with pytest.raises(RequestStopped, match="budget"):
        client.complete([], operation="translation.body")
    now = [0.0]
    limits = RequestLimits(_graph(budget={"deadline_seconds": 1}), clock=lambda: now[0])
    now[0] = 2
    with pytest.raises(RequestStopped, match="deadline"):
        limits.check()
    other = RequestLimits(_graph())
    other.cancel()
    with pytest.raises(RequestCancelled, match="cancelled"):
        other.wait_for_retry(600)


def test_inference_fingerprint_ignores_aliases_credentials_and_transport_controls():
    before = _graph()
    raw = before.model_dump()
    raw["providers"]["renamed"] = {
        **raw["providers"].pop("a"),
        "api_key_env": "ANOTHER_KEY",
        "timeout": 12,
        "max_retries": 99,
        "max_concurrency": 20,
    }
    raw["models"]["renamed/first"] = raw["models"].pop("a/first")
    for route in raw["routes"].values():
        if route["model"] == "a/first":
            route["model"] = "renamed/first"
    after = LLMConfig.model_validate(raw)
    assert inference_snapshot(before, ("translation.body",)) == inference_snapshot(
        after, ("translation.body",)
    )
    raw["models"]["renamed/different"] = raw["models"].pop("renamed/first")
    for route in raw["routes"].values():
        if route["model"] == "renamed/first":
            route["model"] = "renamed/different"
    changed = LLMConfig.model_validate(raw)
    assert inference_snapshot(before, ("translation.body",)) != inference_snapshot(
        changed, ("translation.body",)
    )


def test_preset_and_operation_override_are_independent():
    from wenyi_core.llm.routing import resolve_routes

    cfg = Config.from_dict(
        {
            "llm": {
                "preset": "deepseek",
                "providers": {"local": {"kind": "fake"}},
                "models": {"local/editor-v1": {}},
                "routes": {"review.verify": {"model": "local/editor-v1"}},
            }
        }
    )
    routes = resolve_routes(cfg.llm)
    assert routes["review.verify"].model == "editor-v1"
    assert routes["review.scan"].provider_kind == "deepseek"
    assert routes["autofix.verify"].provider_kind == "deepseek"
    assert routes["review.fix"].provider_kind == "deepseek"


def test_unknown_operation_fails_before_constructing_clients():
    with pytest.raises(ValueError, match="review.verfy"):
        Config.from_dict(
            {
                "llm": {
                    "preset": "deepseek",
                    "routes": {"review.verfy": {"model": "deepseek/deepseek-flash"}},
                }
            }
        )


def test_direct_selection_does_not_accept_a_legacy_tier():
    with pytest.raises(ValueError, match="Extra inputs"):
        Config.from_dict(
            {
                "llm": {
                    "preset": "deepseek",
                    "routes": {
                        "review.verify": {"tier": "strong", "model": "deepseek/deepseek-flash"}
                    },
                }
            }
        )


def test_failed_attempt_releases_token_reservation():
    limits = RequestLimits(_graph(budget={"max_tokens": 1000}))
    with pytest.raises(RuntimeError):
        with limits.attempt("a", 900, lambda *args, **kwargs: None):
            raise RuntimeError("provider failed")
    assert limits.reserved_tokens == 0
    # The failed attempt must not make an equal-sized retry look unaffordable.
    with limits.attempt("a", 900, lambda *args, **kwargs: None):
        pass
    assert limits.reserved_tokens == 900


def test_budget_exhaustion_emits_audit_event_before_stopping():
    limits = RequestLimits(_graph(budget={"max_requests": 1}))
    events = []
    with limits.attempt("a", 10, lambda event, **data: events.append((event, data))):
        pass
    with pytest.raises(RequestStopped, match="request budget"):
        with limits.attempt("a", 10, lambda event, **data: events.append((event, data))):
            pass
    exhausted = [data for event, data in events if event == "llm_budget_exhausted"]
    assert len(exhausted) == 1
    assert exhausted[0]["reason"] == "request_budget"
    assert exhausted[0]["limit"] == 1


def test_token_budget_exhaustion_emits_audit_event_before_stopping():
    limits = RequestLimits(_graph(budget={"max_tokens": 1000}))
    events = []
    with pytest.raises(RequestStopped, match="token reservation budget"):
        with limits.attempt("a", 1100, lambda event, **data: events.append((event, data))):
            pass
    exhausted = [data for event, data in events if event == "llm_budget_exhausted"]
    assert len(exhausted) == 1
    assert exhausted[0]["reason"] == "token_budget"
    assert exhausted[0]["estimate"] == 1100
    assert exhausted[0]["limit"] == 1000


def test_token_estimate_applies_configured_divisor(monkeypatch):
    client = RoutedLLMClient(_graph(budget={"token_estimate_divisor": 4.0}))
    events = []
    client.set_event_sink(lambda event, **data: events.append({"event": event, **data}))

    def request(self, messages, model, **kwargs):
        raise _ProviderDeniedError("denied")

    monkeypatch.setattr(FakeProvider, "_request", request)
    with pytest.raises(_ProviderDeniedError):
        client.complete([], operation="translation.body")
    started = [row for row in events if row["event"] == "llm_request_started"]
    assert [row["estimated_tokens"] for row in started] == [256 + 128]


def test_budget_token_estimate_divisor_validation():
    config = _graph(budget={"token_estimate_divisor": 1.5})
    assert config.budget.token_estimate_divisor == 1.5
    for bad in (0, -1, float("inf"), float("nan")):
        with pytest.raises(ValidationError):
            _graph(budget={"token_estimate_divisor": bad})

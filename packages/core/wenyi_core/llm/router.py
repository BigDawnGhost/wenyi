"""Route registered operations through reusable adapters and one usage ledger."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from dataclasses import asdict, replace
from threading import Lock
from typing import Any
from uuid import uuid4

from .base import LLMClient, Messages
from .configuration import LLMConfig
from .credentials import CredentialRedactor, validate_credential
from .errors import describe_provider_failure
from .limits import RequestLimits
from .operations import require_operation
from .registry import provider_spec
from .retrying import is_request_failure, is_retryable_provider_error, safe_provider_error
from .routing import ResolvedRoute, model_route, operation_route, resolve_routes
from .transport import ProviderAdapter, RequestContext
from .usage import UsageSample


class RoutedLLMClient(LLMClient):
    """Freeze one routing plan per invocation; adapters never own cumulative usage."""

    def __init__(
        self,
        config: LLMConfig,
        *,
        credentials: Mapping[str, str | None] | None = None,
        adapters: Mapping[str, ProviderAdapter] | None = None,
        custom_steps_like: str | None = None,
        uniform_errors: bool = False,
    ) -> None:
        """Route registered operations; unregistered ones are errors unless
        ``custom_steps_like`` names the operation whose model serves a caller's own steps.
        ``adapters`` supplies connections that configuration alone cannot construct.
        Failed requests raise ProviderRequestError if there are ``credentials``, which the
        provider's own error could repeat. ``uniform_errors`` does the same without them and
        keeps that error as the cause, so that callers need not know every provider's classes.
        """
        super().__init__()
        self._uniform_errors = uniform_errors
        self._custom_steps_like = custom_steps_like
        self.config = LLMConfig.model_validate(config.model_dump())
        self._credentials = dict(credentials) if credentials is not None else None
        self._redact = None
        if self._credentials is not None:
            for secret in self._credentials.values():
                validate_credential(secret)
            self._redact = CredentialRedactor(self._credentials.values())
        self.routes = resolve_routes(self.config)
        self.limits = RequestLimits(self.config)
        self._adapters: dict[str, ProviderAdapter] = dict(adapters or {})
        self._adapter_lock = Lock()

    def _log_event_sink_error(self, event: str) -> None:
        if self._redact is None:
            super()._log_event_sink_error(event)
        else:
            # The active exception context may still hold the raw provider failure.
            logging.getLogger(__name__).error("Failed to write LLM event: %s", event)

    def adapter(self, connection: str) -> ProviderAdapter:
        with self._adapter_lock:
            if connection not in self._adapters:
                cfg = self.config.providers[connection]
                adapter_type = provider_spec(cfg.kind).adapter_type()
                self._adapters[connection] = (
                    adapter_type(cfg)
                    if self._credentials is None
                    else adapter_type(cfg, credentials=(self._credentials.get(connection),))
                )
            return self._adapters[connection]

    def validate_credentials(self, operations: Iterable[str] | None = None) -> None:
        connections: set[str] = set()
        for operation in self.routes if operations is None else operations:
            require_operation(operation)
            route = self.routes[operation]
            connections.add(route.provider)
            self._validate_token_reservation(route)
            for profile in route.fallbacks:
                fallback = model_route(self.config, operation, profile, origin="fallback")
                connections.add(fallback.provider)
                self._validate_token_reservation(fallback)
        for connection in sorted(connections):
            self.adapter(connection).validate_credentials()

    def cancel(self) -> None:
        self.limits.cancel()

    def model_names(self) -> dict[str, str]:
        """Return the ``connection/model`` behind each identity in the usage summary."""
        operation = next(iter(self.routes))
        return {
            model_route(self.config, operation, name, origin="name").model_identity: name
            for name in self.config.models
        }

    def probe_profiles(
        self, profiles: Iterable[str] | None = None, *, timeout: float | None = None
    ) -> list:
        """Send live probes using this invocation's frozen configuration and credentials."""
        from .connectivity import DEFAULT_PROBE_TIMEOUT, probe_profiles

        return probe_profiles(
            self.config,
            profiles,
            credentials=self._credentials,
            timeout=DEFAULT_PROBE_TIMEOUT if timeout is None else timeout,
        )

    def request_snapshot(self, operation: str) -> dict[str, Any]:
        """Describe this client's effective routes without reading credentials or emitting events."""
        require_operation(operation)
        primary = self.routes[operation]
        routes = [
            primary,
            *(
                model_route(self.config, operation, profile, origin="explicit fallback")
                for profile in primary.fallbacks
            ),
        ]
        connections = {}
        protocols = {}
        for route in routes:
            connection = self.config.providers[route.provider]
            adapter = provider_spec(route.provider_kind).adapter_type()
            metadata = connection.model_dump(mode="json")
            metadata["base_url"] = route.endpoint
            metadata["api_key_env"] = connection.api_key_env or adapter.default_api_key_env
            connections[route.provider] = metadata
            protocols[route.provider] = adapter.protocol_version
        return {
            "operation": operation,
            "primary": primary.describe(),
            "fallbacks": [route.describe() for route in routes[1:]],
            "connections": connections,
            "adapter_protocols": protocols,
        }

    def complete(
        self,
        messages: Messages,
        *,
        operation: str,
        json_mode: bool = False,
        max_tokens: int | None = None,
    ) -> str:
        if self._custom_steps_like is not None and operation not in self.routes:
            # A caller's own label: same model, its own line in the usage report.
            route = (
                self.routes[self._custom_steps_like]
                if max_tokens is None
                else operation_route(self.config, self._custom_steps_like, output_hint=max_tokens)
            )
            primary = replace(route, operation=operation, origin="custom step", fallbacks=())
            return self._complete(messages, primary, json_mode=json_mode)
        require_operation(operation)
        primary = self.routes[operation]
        return self._complete(messages, primary, json_mode=json_mode, max_tokens=max_tokens)

    def _complete(
        self,
        messages: Messages,
        primary: ResolvedRoute,
        *,
        json_mode: bool,
        max_tokens: int | None = None,
    ) -> str:
        operation = primary.operation
        if max_tokens is not None:
            primary = operation_route(self.config, operation, output_hint=max_tokens)
        routes = [
            primary,
            *(
                model_route(
                    self.config,
                    operation,
                    profile,
                    origin="explicit fallback",
                    output_hint=max_tokens,
                )
                for profile in primary.fallbacks
            ),
        ]
        call_id = uuid4().hex
        attempt_number = 0
        for position, route in enumerate(routes):
            self.limits.check()
            metadata = {
                "call_id": call_id,
                "operation": operation,
                "stage": operation,
                "profile": route.profile,
                "connection": route.provider,
                "provider": route.provider_kind,
                "model": route.model,
                "inference_fingerprint": route.fingerprint,
                "max_output_tokens": route.max_output_tokens,
                "adapter_protocol": (
                    provider_spec(route.provider_kind).adapter_type().protocol_version
                ),
            }

            def emit(event: str, **payload) -> None:
                data = {**metadata, "attempt": attempt_number, **payload}
                if self._redact is not None:
                    data = {
                        key: self._redact(value) if isinstance(value, str) else value
                        for key, value in data.items()
                    }
                self._emit_event(event, **data)

            emit("llm_request_scheduled")
            active_reservation = None

            def record(sample: UsageSample | None) -> None:
                if sample is not None and active_reservation is not None:
                    active_reservation.actual_tokens = sample.total_tokens
                self.usage.record(
                    "direct",  # Schema v3 ledgers retain the historical attribution bucket.
                    sample,
                    operation,
                    provider=route.provider_identity,
                    model=route.model_identity,
                    labels={
                        route.provider_identity: f"{route.provider_kind} {route.endpoint or ''}".strip(),
                        route.model_identity: f"{route.provider_kind} / {route.model}",
                    },
                )
                if sample is not None:
                    emit("llm_usage", **asdict(sample))

            @contextmanager
            def attempt_scope():
                nonlocal active_reservation, attempt_number
                self._validate_token_reservation(route)
                payload = len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))
                divisor = self.config.budget.token_estimate_divisor
                estimate = int(payload / divisor) + 256 + (route.max_output_tokens or 0)
                with self.limits.attempt(route.provider, estimate, emit) as reservation:
                    active_reservation = reservation
                    attempt_number += 1
                    emit("llm_request_started", estimated_tokens=estimate)
                    try:
                        yield
                    finally:
                        active_reservation = None

            context = RequestContext(
                operation,
                route.profile,
                route.max_output_tokens,
                emit,
                record,
                attempt_scope,
                self.limits.wait_for_retry,
                self._redact,
                self.limits.cancelled.is_set,
            )
            safe_error = None
            try:
                result = self.adapter(route.provider).generate(
                    [dict(message) for message in messages],
                    route.request_model(),
                    json_mode=json_mode,
                    context=context,
                )
            except Exception as error:
                emit(
                    "llm_request_failed",
                    error_type=type(error).__name__,
                    **describe_provider_failure(error).log_fields(),
                )
                if position == len(routes) - 1 or not is_retryable_provider_error(
                    error, operation=operation
                ):
                    adapter_type = provider_spec(route.provider_kind).adapter_type()
                    own = adapter_type.runs_callers_code
                    mistake = own and not is_request_failure(error)
                    if self._credentials is None and (mistake or not self._uniform_errors):
                        raise
                    # Words of the caller. Those of a provider may repeat the key it was sent.
                    words = own and self._credentials is None
                    safe_error = safe_provider_error(
                        error,
                        provider=route.provider_kind,
                        operation=operation,
                        detail=f"{type(error).__name__}: {error}" if words else "",
                    )
                    if self._credentials is None:
                        raise safe_error from error
                else:
                    emit("llm_model_failover", next_profile=routes[position + 1].profile)
            else:
                emit("llm_request_completed")
                return result
            # Raise outside the handler: do not retain even a suppressed SDK context.
            if safe_error is not None:
                raise safe_error from None
        raise RuntimeError("No model route was selected")

    def _validate_token_reservation(self, route: ResolvedRoute) -> None:
        connection = self.config.providers[route.provider]
        quota = self.config.quotas.get(connection.quota_group or "")
        if (
            self.config.budget.max_tokens or (quota and quota.tokens_per_minute)
        ) and route.max_output_tokens is None:
            raise ValueError(
                f"{route.operation}: token limits require an explicit max_output_tokens"
            )

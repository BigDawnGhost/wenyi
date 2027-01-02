"""Shared transient-error classification, backoff and retry events for LLM providers."""

from __future__ import annotations

import logging
import ssl
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, ClassVar, Final

import httpx
import httpx2
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)

from ..errors import WenyiError
from .limits import CANCEL_MESSAGE, RequestCancelled, RequestStopped

_LOGGER = logging.getLogger(__name__)
_RETRYABLE_STATUS_CODES = {408, 409, 429}
# Provider stops that should leave Review resumable even when automatic retry gives up.
_RESUMABLE_INTERRUPT_STATUS_CODES = frozenset({402, 408, 409, 429})
# The OpenAI SDK raises HTTPX2 errors; the Google SDK still raises HTTPX errors.
_PERMANENT_TRANSPORT_ERRORS = (
    httpx.InvalidURL,
    httpx.LocalProtocolError,
    httpx.UnsupportedProtocol,
    httpx2.InvalidURL,
    httpx2.LocalProtocolError,
    httpx2.UnsupportedProtocol,
    ssl.SSLCertVerificationError,
)
_TIMEOUT_ERRORS = (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException)
_CONNECTION_ERRORS = (
    ConnectionError,
    httpx.NetworkError,
    httpx.ProxyError,
    httpx.RemoteProtocolError,
    httpx2.NetworkError,
    httpx2.ProxyError,
    httpx2.RemoteProtocolError,
)
_MAX_WAIT_SECONDS = 30.0
_FALLBACK_WAIT = wait_random_exponential(multiplier=1, max=_MAX_WAIT_SECONDS)


class InvalidCredentialError(WenyiError, RuntimeError):
    """The provider rejected the API key but reported it with a status other than 401."""

    code: ClassVar[str] = "llm_invalid_credential"
    retryable: ClassVar[bool] = False
    status_code: ClassVar[int] = 401


class EmptyResponseError(WenyiError, RuntimeError):
    """The model returned no usable text in standard response fields."""

    code: ClassVar[str] = "llm_empty_response"
    retryable: ClassVar[bool] = True


class InterruptedStreamError(WenyiError, ConnectionError):
    """A streamed response ended before the model reported that it had finished."""

    code: ClassVar[str] = "llm_interrupted_stream"
    retryable: ClassVar[bool] = True


class TruncatedResponseError(WenyiError, RuntimeError):
    """The provider stopped generation at its output token limit."""

    code: ClassVar[str] = "llm_truncated_response"
    # A truncated answer is not fixed by asking again; the caller has to
    # change how it splits the work.
    retryable: ClassVar[bool] = False


class ProviderRequestError(WenyiError, RuntimeError):
    """A credential-scoped failure containing only stable, safe classifications."""

    code: ClassVar[str] = "llm_provider_request"

    def __init__(
        self,
        *,
        provider: str,
        operation: str,
        error_type: str,
        status_code: int | None,
        reason: str | None,
        resumable: bool,
        detail: str = "",
    ):
        self.status_code = status_code
        self.reason = reason
        self.resumable = resumable
        super().__init__(
            f"Model request failed: provider={provider} operation={operation} "
            f"error_type={error_type} status={status_code or 'unknown'}"
            + (f": {detail}" if detail else "")
        )


class _SafeTruncatedResponseError(ProviderRequestError, TruncatedResponseError):
    """Retain translation's alignment-recovery signal without provider details."""


class _SafeEmptyResponseError(ProviderRequestError, EmptyResponseError):
    """Retain that the model did reply, so that optional steps can keep what they have."""


def safe_provider_error(
    error: Exception, *, provider: str, operation: str, detail: str = ""
) -> ProviderRequestError:
    """Classify before discarding the SDK exception, its request and its cause chain.

    ``detail`` ends the message. The caller vouches that it contains no credential.
    """
    reason = retry_reason(error)
    truncated = any(isinstance(item, TruncatedResponseError) for item in _exception_chain(error))
    error_class = ProviderRequestError
    if truncated:
        error_class = _SafeTruncatedResponseError
    elif reason == "empty_response":
        error_class = _SafeEmptyResponseError
    status = error_status_code(error)
    return error_class(
        provider=provider,
        operation=operation,
        error_type="truncated_response"
        if truncated
        else reason or ("http_error" if status is not None else "provider_error"),
        status_code=status,
        reason=reason,
        resumable=is_resumable_provider_interrupt(error),
        detail=detail,
    )


def _exception_chain(error: Any) -> Iterator[Any]:
    """Walk the exception cause chain while guarding against cycles."""
    current = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        cause = getattr(current, "__cause__", None)
        current = cause if cause is not None else getattr(current, "__context__", None)


def _response(error: Any) -> Any:
    """Return the exception's HTTP response if present."""
    return getattr(error, "response", None)


def _header(error: Any, name: str) -> str | None:
    """Read one response header; return None if absent or unreadable."""
    for item in _exception_chain(error):
        headers = getattr(_response(item), "headers", None)
        getter = getattr(headers, "get", None)
        if not callable(getter):
            continue
        value = getter(name)
        if value is not None:
            return str(value).strip()
    return None


def error_status_code(error: Any) -> int | None:
    """Extract HTTP status from provider exceptions and responses using duck typing."""
    for item in _exception_chain(error):
        response = _response(item)
        candidates = (
            getattr(item, "status_code", None),
            getattr(response, "status_code", None),
            getattr(response, "status", None),
            getattr(item, "code", None),
        )
        for value in candidates:
            if isinstance(value, bool):
                continue
            if isinstance(value, int):
                code = value
            elif isinstance(value, str):
                try:
                    code = int(value)
                except ValueError:
                    continue
            else:
                continue
            if 100 <= code <= 599:
                return code
    return None


def _matches_type_name(error: Any, name: str) -> bool:
    """Detect an SDK exception class by name, avoiding an eager SDK import."""
    return any(type(item).__name__ == name for item in _exception_chain(error))


def is_connection_error(error: Any) -> bool:
    """Return True for provider connection failures without importing the SDK."""
    return _matches_type_name(error, "APIConnectionError")


def is_sdk_timeout_error(error: Any) -> bool:
    """Return True for provider timeout failures without importing the SDK."""
    return _matches_type_name(error, "APITimeoutError")


def _retry_override(error: Any) -> bool | None:
    """Read the explicit x-should-retry instruction from compatible endpoints."""
    value = (_header(error, "x-should-retry") or "").lower()
    if value == "true":
        return True
    if value == "false":
        return False
    return None


def retry_reason(error: Any, *, operation: str | None = None) -> str | None:
    """Return a stable transient-error reason, or None for permanent failures.
    Respect x-should-retry and retry 408/409/429/5xx. Without a status code, accept only
    explicit network, remote-protocol or timeout errors. Fail immediately for malformed
    URLs, TLS certificates and local protocol configuration errors. Empty responses are
    retryable; truncated responses are retryable only for summary operations.
    """
    if isinstance(error, ProviderRequestError):
        if isinstance(error, TruncatedResponseError):
            return (
                "truncated_response" if operation in {"synopsis.chapter", "synopsis.book"} else None
            )
        return error.reason
    override = _retry_override(error)
    if override is not None:
        return "server_requested_retry" if override else None

    status_code = error_status_code(error)
    if status_code is not None:
        if status_code in _RETRYABLE_STATUS_CODES or status_code >= 500:
            return f"http_{status_code}"
        return None

    chain = list(_exception_chain(error))
    if any(isinstance(item, TruncatedResponseError) for item in chain):
        # Translation owns alignment recovery; only summary operations retry this stop here.
        return "truncated_response" if operation in {"synopsis.chapter", "synopsis.book"} else None
    if any(isinstance(item, EmptyResponseError) for item in chain):
        return "empty_response"

    if any(isinstance(item, _PERMANENT_TRANSPORT_ERRORS) for item in chain):
        return None

    for item in chain:
        if isinstance(item, _TIMEOUT_ERRORS) or is_sdk_timeout_error(item):
            return "timeout"
        if is_connection_error(item) or isinstance(item, _CONNECTION_ERRORS):
            return "connection"
    return None


def is_request_failure(error: Any) -> bool:
    """Tell a request that failed, for good or not, from a mistake in the code that sent it."""
    known = (*_PERMANENT_TRANSPORT_ERRORS, TruncatedResponseError)
    return (
        error_status_code(error) is not None
        or retry_reason(error) is not None
        or any(isinstance(item, known) for item in _exception_chain(error))
    )


def is_retryable_provider_error(error: Any, *, operation: str | None = None) -> bool:
    """Determine whether a provider exception qualifies for automatic retry."""
    return retry_reason(error, operation=operation) is not None


def is_resumable_provider_interrupt(error: Any) -> bool:
    """Return True when a provider failure should be logged as ``interrupted``.

    Covers automatic-retry cases plus payment/quota stops such as HTTP 402. Other errors
    may still finish as ``failed`` for diagnosis while remaining resume-eligible.
    """
    if isinstance(error, ProviderRequestError):
        return error.resumable
    if is_retryable_provider_error(error):
        return True
    status_code = error_status_code(error)
    if status_code is not None and (
        status_code in _RESUMABLE_INTERRUPT_STATUS_CODES or status_code >= 500
    ):
        return True
    message = str(error).lower()
    return "insufficient balance" in message or "insufficient_quota" in message


def _retry_after_seconds(error: Any) -> float | None:
    """Parse Retry-After/retry-after-ms and cap the wait at a safe upper bound."""
    milliseconds = _header(error, "retry-after-ms")
    if milliseconds:
        try:
            return min(_MAX_WAIT_SECONDS, max(0.0, float(milliseconds) / 1000))
        except ValueError:
            pass

    value = _header(error, "retry-after")
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            target = parsedate_to_datetime(value)
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            seconds = (target - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return min(_MAX_WAIT_SECONDS, max(0.0, seconds))


def wait_for_provider_retry(retry_state: RetryCallState) -> float:
    """Prefer server retry headers; otherwise use exponential backoff with jitter."""
    error = retry_state.outcome.exception() if retry_state.outcome else None
    server_wait = _retry_after_seconds(error)
    if server_wait is not None:
        return server_wait
    return float(_FALLBACK_WAIT(retry_state))


def _request_id(error: Any) -> str | None:
    """Extract the provider request ID for correlation with server logs."""
    for item in _exception_chain(error):
        value = getattr(item, "request_id", None)
        if value:
            return str(value)
    return _header(error, "x-request-id") or _header(error, "request-id")


@dataclass(frozen=True)
class RetryReporter:
    """Record retry waits and exhaustion in standard logs and optional book events."""

    provider: str
    profile: str
    stage: str | None
    max_attempts: int
    emit: Callable[..., None]
    redact: Callable[[str], str] | None = None

    def _error_fields(self, error: Any) -> dict[str, Any]:
        """Build safe error fields excluding request bodies, response bodies and credentials."""
        fields = {
            "reason": retry_reason(error, operation=self.stage) or "not_retryable",
            "error_type": type(error).__name__,
            "status_code": error_status_code(error),
            "request_id": _request_id(error),
        }
        if self.redact is not None:
            fields = {
                key: self.redact(value) if isinstance(value, str) else value
                for key, value in fields.items()
            }
        return fields

    def before_sleep(self, retry_state: RetryCallState) -> None:
        """Tenacity callback recording failed attempts, the next attempt and actual wait
        duration.
        """
        error = retry_state.outcome.exception() if retry_state.outcome else None
        wait_seconds = float(retry_state.next_action.sleep if retry_state.next_action else 0.0)
        fields = self._error_fields(error)
        payload = {
            "provider": self.provider,
            "profile": self.profile,
            "stage": self.stage,
            "failed_attempt": retry_state.attempt_number,
            "next_attempt": retry_state.attempt_number + 1,
            "max_attempts": self.max_attempts,
            "wait_seconds": round(wait_seconds, 3),
            "wait_source": (
                "server" if _retry_after_seconds(error) is not None else "exponential_jitter"
            ),
            **fields,
        }
        self.emit("llm_retry_wait", **payload)
        _LOGGER.warning(
            "LLM request retrying: provider=%s stage=%s profile=%s attempt=%s/%s "
            "wait=%.3fs reason=%s error=%s request_id=%s",
            self.provider,
            self.stage or "unknown",
            self.profile,
            retry_state.attempt_number,
            self.max_attempts,
            wait_seconds,
            fields["reason"],
            fields["error_type"],
            fields["request_id"] or "unknown",
        )

    def exhausted(self, error: Any) -> None:
        """Record exhaustion after every allowed attempt fails; preserve the original
        exception.
        """
        fields = self._error_fields(error)
        payload = {
            "provider": self.provider,
            "profile": self.profile,
            "stage": self.stage,
            "attempts": self.max_attempts,
            **fields,
        }
        self.emit("llm_retry_exhausted", **payload)
        _LOGGER.error(
            "LLM retries exhausted: provider=%s stage=%s profile=%s attempts=%s "
            "reason=%s error=%s request_id=%s",
            self.provider,
            self.stage or "unknown",
            self.profile,
            self.max_attempts,
            fields["reason"],
            fields["error_type"],
            fields["request_id"] or "unknown",
        )


def provider_retry(
    max_retries: int,
    reporter: RetryReporter,
    *,
    sleep: Callable[[float], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
):
    """Build the selective retry decorator shared by remote providers."""

    def exhausted(retry_state: RetryCallState):
        """Record exhaustion at the stop condition and re-raise the last original exception."""
        error = retry_state.outcome.exception() if retry_state.outcome else None
        if error is None:  # pragma: no cover - Defensive guard for invalid Tenacity state.
            raise RuntimeError("LLM retry stopped without an exception")
        if not isinstance(error, RequestStopped):
            # Cancellation is a cooperative stop, not a retry-budget exhaustion worth alerting.
            reporter.exhausted(error)
        raise error

    def cancellable_sleep(seconds: float) -> None:
        """Bound every backoff slice so cancellation lands without provider permits."""
        if should_cancel is None:
            return
        deadline = time.monotonic() + max(0.0, seconds)
        while True:
            if should_cancel():
                raise RequestCancelled(CANCEL_MESSAGE)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.1, remaining))

    def decorate(operation):
        if should_cancel is None:
            wrapped = operation
        else:
            cancel_check: Final[Callable[[], bool]] = should_cancel

            def wrapped(*args, **kwargs):
                if cancel_check():
                    raise RequestCancelled(CANCEL_MESSAGE)
                return operation(*args, **kwargs)

        retrying_sleep = sleep
        if retrying_sleep is None and should_cancel is not None:
            retrying_sleep = cancellable_sleep
        retry_kwargs: dict[str, Any] = {}
        if retrying_sleep is not None:
            retry_kwargs["sleep"] = retrying_sleep
        return retry(
            stop=stop_after_attempt(max(1, max_retries + 1)),
            wait=wait_for_provider_retry,
            retry=retry_if_exception(
                lambda error: is_retryable_provider_error(error, operation=reporter.stage)
            ),
            before_sleep=reporter.before_sleep,
            retry_error_callback=exhausted,
            **retry_kwargs,
        )(wrapped)

    return decorate


__all__ = [
    "EmptyResponseError",
    "InterruptedStreamError",
    "ProviderRequestError",
    "RetryReporter",
    "TruncatedResponseError",
    "error_status_code",
    "is_request_failure",
    "is_resumable_provider_interrupt",
    "is_retryable_provider_error",
    "provider_retry",
    "retry_reason",
    "wait_for_provider_retry",
]

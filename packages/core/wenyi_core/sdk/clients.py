"""Plug a local model, existing HTTP client, or inference service into Core.

The host owns inference, credentials, transport limits and retries. No preset,
provider registration, SDK connection or live validation call is required.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from concurrent.futures import CancelledError
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Any

from ..errors import WenyiError
from ..llm.base import LLMClient, Messages
from ..llm.usage import UsageSample

__all__ = ["ModelCallError", "ModelReply", "ModelRequest", "UsageSample", "model_client"]


class ModelCallError(WenyiError, RuntimeError):
    """A host-owned inference callback failed; its private diagnostic stays with the host."""

    code = "external_model_failed"


@dataclass(frozen=True)
class ModelRequest:
    operation: str
    messages: tuple[Mapping[str, str], ...]
    json_mode: bool
    max_tokens: int | None


@dataclass(frozen=True)
class ModelReply:
    """Raw model text and actual provider-reported usage, if available."""

    text: str
    usage: UsageSample | None = None


def model_client(
    generate: Callable[[ModelRequest], str | ModelReply],
    *,
    revision: str | None = None,
    cancel: Callable[[], None] | None = None,
) -> LLMClient:
    """Adapt a synchronous callable. Only persisted book workflows require a revision.

    Change the revision when the actual model, dispatch rules, weights or other
    inference semantics change. Use a nonsecret value, never an API key or signed URL.
    Return the usual response for the requested operation, not an SDK-specific decoder.
    """
    if not callable(generate) or (cancel is not None and not callable(cancel)):
        raise TypeError("generate and any supplied cancel callback must be callable")
    if revision is not None and (not isinstance(revision, str) or not revision.strip()):
        raise ValueError("A model revision must be a nonempty string")
    key = hashlib.sha256(revision.encode()).hexdigest() if revision is not None else None
    return _CallableModel(generate, key, cancel)


class _CallableModel(LLMClient):
    def __init__(
        self,
        generate: Callable[[ModelRequest], str | ModelReply],
        key: str | None,
        cancel: Callable[[], None] | None,
    ) -> None:
        super().__init__()
        self._generate, self._key, self._cancel = generate, key, cancel

    @property
    def model_state_key(self) -> str:
        if self._key is None:
            raise ValueError("Persisted workflows with a custom model require a model revision")
        return self._key

    def request_snapshot(self, operation: str) -> dict[str, Any] | None:
        # In-memory calls without a stable model identity must not claim a replay key.
        if self._key is None:
            return None
        return {"operation": operation, "external_model_revision": self._key}

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel()

    def complete(
        self,
        messages: Messages,
        *,
        operation: str,
        json_mode: bool = False,
        max_tokens: int | None = None,
    ) -> str:
        request = ModelRequest(
            operation, tuple(MappingProxyType(dict(m)) for m in messages), json_mode, max_tokens
        )
        try:
            reply = self._generate(request)
        except CancelledError:
            raise
        except Exception:
            # Book jobs can persist agent diagnostics. Do not propagate a host's request
            # excerpts, signed URLs or credentials into them; cancellation still propagates.
            raise ModelCallError("The host model failed to generate a response") from None
        if isinstance(reply, str):
            return reply
        if not isinstance(reply, ModelReply) or not isinstance(reply.text, str):
            raise TypeError("A model callback must return text or a ModelReply containing text")
        if reply.usage is not None:
            if not isinstance(reply.usage, UsageSample):
                raise TypeError("ModelReply.usage must be a UsageSample or None")
            self.usage.record(
                "external", reply.usage, operation, provider="external", model="external"
            )
            # Expose measured usage to the call recorder. Transport attempts and
            # routing are owned by the host, so do not infer or emit them here.
            self._emit_event(
                "llm_usage",
                operation=operation,
                stage=operation,
                provider="external",
                model="external",
                **asdict(reply.usage),
            )
        return reply.text

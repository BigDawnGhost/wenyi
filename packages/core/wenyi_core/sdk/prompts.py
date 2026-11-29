"""Replace complete model conversations for selected, official Wenyi stages.

Callbacks are local Python code and may run concurrently. They do not select routes,
change output contracts, add tools, or install settings for other clients.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from ..llm.base import LLMClient, Messages
from ..llm.prompt_stages import RequestPreparationError, RequestTurnKind, RequestVariant

if TYPE_CHECKING:
    from ..config import Config

__all__ = [
    "PromptReplacement",
    "PromptReplacementError",
    "PromptRequest",
    "PromptStage",
    "PromptTurn",
    "has_prompt_replacements",
    "with_prompts",
    "workflow_prompt_namespace",
]

_ROLES = frozenset({"system", "user", "assistant"})


class PromptStage(str, Enum):
    """A model-facing Wenyi stage; several stages can use the same model route."""

    LANGUAGE_DETECT = "language.detect"
    ANALYSIS_STYLE = "analysis.style"
    SYNOPSIS_CHAPTER = "synopsis.chapter"
    SYNOPSIS_CHAPTER_MERGE = "synopsis.chapter.merge"
    SYNOPSIS_BOOK = "synopsis.book"
    TRANSLATION_BODY = "translation.body"
    TRANSLATION_FALLBACK = "translation.body.fallback"
    TRANSLATION_TITLE = "translation.title"
    POLISH_BODY = "polish.body"
    POLISH_CONTINUE = "polish.body.continue"
    PRECISION_DRAFT = "precision.draft"
    PRECISION_SYNTHESIS = "precision.synthesis"
    GLOSSARY_EXTRACT = "glossary.extract"
    GLOSSARY_ALIGN_HISTORY = "glossary.align_history"
    GLOSSARY_NOTE = "glossary.note"
    ANNOTATION_ALIGN = "annotation.align"
    ANNOTATION_ALIGN_RANGE = "annotation.align.range"
    REVIEW_SCAN = "review.scan"
    REVIEW_RECHECK = "review.recheck"
    REVIEW_VERIFY = "review.verify"
    REVIEW_ARBITRATE = "review.arbitrate"
    REVIEW_FIX = "review.fix"
    AUTOFIX_VERIFY = "autofix.verify"
    AUTOFIX_FIX = "autofix.fix"

    @property
    def operation(self) -> str:
        """The registered routing ID; prompt replacement never changes it."""
        return self._request_key()[0]

    def _request_key(self) -> tuple[str, RequestVariant | None]:
        return _VARIANT_REQUESTS.get(self, (self.value, None))


_VARIANT_REQUESTS: Mapping[PromptStage, tuple[str, RequestVariant]] = MappingProxyType(
    {
        PromptStage.SYNOPSIS_CHAPTER_MERGE: ("synopsis.chapter", "merge"),
        PromptStage.TRANSLATION_FALLBACK: ("translation.body", "fallback"),
        PromptStage.POLISH_CONTINUE: ("polish.body", "continuation"),
        PromptStage.PRECISION_DRAFT: ("translation.body", "precision"),
        PromptStage.PRECISION_SYNTHESIS: ("polish.body", "precision"),
        PromptStage.ANNOTATION_ALIGN_RANGE: ("annotation.align", "range"),
        PromptStage.REVIEW_RECHECK: ("review.scan", "recheck"),
    }
)
_STAGE_BY_REQUEST = MappingProxyType({stage._request_key(): stage for stage in PromptStage})


class PromptTurn(str, Enum):
    """Why the operation needs another model-visible request."""

    INITIAL = "initial"
    TOOL = "tool"
    REPAIR = "repair"


class PromptReplacementError(RequestPreparationError):
    """The caller's prompt callback failed or did not return valid messages."""


@dataclass(frozen=True)
class PromptRequest:
    """The request ready to send, with immutable copies of its model-visible messages.

    Turn numbers start at zero within a conversation or bounded output-retry sequence.
    Transport retries and model fallbacks reuse the already prepared request.
    """

    stage: PromptStage
    operation: str
    turn: int
    turn_kind: PromptTurn
    default_messages: tuple[Mapping[str, str], ...]
    json_mode: bool
    max_tokens: int | None


PromptReplacement = Callable[[PromptRequest], Sequence[Mapping[str, str]] | None]


def with_prompts(
    client: LLMClient,
    replacements: Mapping[PromptStage, PromptReplacement],
    *,
    revision: str | None = None,
) -> LLMClient:
    """Return a client for use as ``client=`` in supported Python SDK operations.

    Return the entire ordered list of messages, or ``None`` to keep the supplied
    defaults. Later turns receive the conversation carried forward by the official
    agent and its latest tool results or repair instructions. A replacement must
    still elicit the official response schema. Do not stack prompt profiles.

    A non-empty, caller-maintained ``revision`` is required for a persisted SDK
    book workflow, which uses separate state from built-in prompts. Change it
    whenever callback behavior or its external inputs change.
    """
    if client.prompt_operations:
        raise ValueError("Pass the underlying client to with_prompts; do not stack profiles")
    if revision is not None and (not isinstance(revision, str) or not revision.strip()):
        raise ValueError("A prompt revision must be a non-empty string")
    profile = {}
    for stage, replacement in replacements.items():
        if not isinstance(stage, PromptStage) or not callable(replacement):
            raise ValueError("Prompt replacements must map PromptStage members to callables")
        profile[stage] = replacement
    return _PromptClient(client, profile, revision) if profile else client


def has_prompt_replacements(client: LLMClient, stages: Iterable[PromptStage]) -> bool:
    """Check for conflicting replacements, not merely for a shared route."""
    return isinstance(client, _PromptClient) and client._has_replacements(stages)


def workflow_prompt_namespace(client: LLMClient) -> str | None:
    """Partition persistent state by external model and prompt identities, never credentials."""
    model = client.model_state_key
    operations = client.prompt_operations
    if not operations and model is None:
        return None
    keys = sorted((op, client.prompt_cache_key(op)) for op in operations)
    if any(key is None for _, key in keys):
        raise ValueError("Persisted workflows require a non-empty prompt revision")
    identity = keys if model is None else {"model": model, "prompts": keys}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def _check_book_routing(client: LLMClient, config: Config) -> None:
    """Checkpoint identities use Config.llm; a routed transport must agree with it."""
    from ..llm.router import RoutedLLMClient

    transport = client._client if isinstance(client, _PromptClient) else client
    if isinstance(transport, RoutedLLMClient) and transport.config != config.llm:
        raise ValueError(
            "Book routing configuration must match the injected model client's configuration"
        )


class _PromptClient(LLMClient):
    def __init__(
        self, client: LLMClient, profile: dict[PromptStage, PromptReplacement], revision: str | None
    ):
        super().__init__(usage=client.usage)
        self._client = client
        self._profile = MappingProxyType(profile)
        self._operations = frozenset(stage.operation for stage in profile)
        self._cache_keys = (
            {
                operation: hashlib.sha256(
                    json.dumps(
                        [revision, sorted(s.value for s in profile if s.operation == operation)]
                    ).encode()
                ).hexdigest()
                for operation in self._operations
            }
            if revision is not None
            else {}
        )

    def _has_replacements(self, stages: Iterable[PromptStage]) -> bool:
        return any(stage in self._profile for stage in stages)

    @property
    def prompt_operations(self) -> frozenset[str]:
        return self._operations

    def prompt_cache_key(self, operation: str) -> str | None:
        return self._cache_keys.get(operation)

    @property
    def model_state_key(self) -> str | None:
        return self._client.model_state_key

    def prepare_messages(
        self,
        messages: Messages,
        *,
        operation: str,
        json_mode: bool = False,
        max_tokens: int | None = None,
        variant: RequestVariant | None = None,
        turn: int = 0,
        turn_kind: RequestTurnKind = "initial",
    ) -> Messages:
        if operation not in self._operations:
            return messages
        stage = _STAGE_BY_REQUEST.get((operation, variant))
        if stage is None:
            raise RequestPreparationError("Request variant does not match its model operation")
        replacement = self._profile.get(stage)
        if replacement is None:
            return messages
        request = PromptRequest(
            stage=stage,
            operation=operation,
            turn=turn,
            turn_kind=PromptTurn(turn_kind),
            default_messages=tuple(MappingProxyType(dict(message)) for message in messages),
            json_mode=json_mode,
            max_tokens=max_tokens,
        )
        try:
            result = replacement(request)
        except Exception:
            # Keep arbitrary caller exception content out of diagnostics and fallback paths.
            raise PromptReplacementError(f"Prompt replacement failed for {stage.value}") from None
        if result is None:
            return messages
        if not isinstance(result, Sequence) or not result:
            raise PromptReplacementError(
                f"Prompt replacement for {stage.value} must return nonempty messages"
            )
        sent: Messages = []
        for message in result:
            if (
                not isinstance(message, Mapping)
                or set(message) != {"role", "content"}
                or not isinstance(message["role"], str)
                or message["role"] not in _ROLES
                or not isinstance(message["content"], str)
            ):
                raise PromptReplacementError(
                    f"Prompt replacement for {stage.value} must return role/content messages"
                )
            sent.append(dict(message))
        return sent

    def complete(
        self,
        messages: Messages,
        *,
        operation: str,
        json_mode: bool = False,
        max_tokens: int | None = None,
    ) -> str:
        with self._client._relay_events(self._emit_event):
            return self._client.complete(
                messages, operation=operation, json_mode=json_mode, max_tokens=max_tokens
            )

    def request_snapshot(self, operation: str) -> dict[str, Any] | None:
        return self._client.request_snapshot(operation)

    def validate_credentials(self, operations: Iterable[str] | None = None) -> None:
        self._client.validate_credentials(operations)

    def probe_profiles(
        self, profiles: Iterable[str] | None = None, *, timeout: float | None = None
    ) -> list:
        return self._client.probe_profiles(profiles, timeout=timeout)

    def cancel(self) -> None:
        self._client.cancel()

    def interrupt_scope(self) -> AbstractContextManager[None]:
        return self._client.interrupt_scope()

    def _log_event_sink_error(self, event: str) -> None:
        self._client._log_event_sink_error(event)

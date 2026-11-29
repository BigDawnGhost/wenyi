"""Prepare, inspect and execute the first request of a standalone model text step."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Literal

from ...llm.base import Messages
from ...models.glossary import GlossaryTerm
from ..languages import PolicyPlan
from . import Passage, _merge, _select


@dataclass(frozen=True)
class PromptInput:
    """Only the passages sent to the model, with their bound translation context."""

    operation: Literal["translation.body", "polish.body"]
    passages: tuple[Passage, ...]
    policy: PolicyPlan
    style: str
    context: str
    next_source: str
    glossary_terms: tuple[GlossaryTerm, ...]
    # An explicit opt-in to official wording; never appended to a replacement.
    default_messages: Callable[[], Messages] = field(repr=False, compare=False)
    book_synopsis: str = ""
    chapter_digest: str = ""

    @property
    def source_lang(self) -> str:
        return self.policy.context.source

    @property
    def target_lang(self) -> str:
        return self.policy.context.target

    @property
    def language_guidance(self) -> str:
        """Effective language guidance; callers choose whether to include it."""
        if self.operation == "translation.body":
            return self.policy.rules_for("translator_system")["lang_guidance"]
        return self.policy.rules_for("polisher_system")["target_guidance"]

    @property
    def punctuation(self) -> str:
        task = "translator_system" if self.operation == "translation.body" else "polisher_system"
        return self.policy.rules_for(task)["punct_rule"]


PromptBuilder = Callable[[PromptInput], Sequence[Mapping[str, str]]]


def _messages(
    prompt: PromptBuilder | None,
    default_messages: Callable[[], Messages],
    *,
    operation: Literal["translation.body", "polish.body"],
    passages: tuple[Passage, ...],
    policy: PolicyPlan,
    glossary_terms: Sequence[GlossaryTerm],
    style: str,
    context: str = "",
    next_source: str = "",
    book_synopsis: str = "",
    chapter_digest: str = "",
) -> Messages:
    """Detach the builder's text messages; never drop or append instructions."""
    if prompt is None:
        return default_messages()
    request = PromptInput(
        operation,
        passages,
        policy,
        style,
        context,
        next_source,
        tuple(deepcopy(glossary_terms)),
        default_messages,
        book_synopsis,
        chapter_digest,
    )
    return _checked_messages(prompt(request))


def _checked_messages(messages: Sequence[Mapping[str, str]]) -> Messages:
    if not isinstance(messages, Sequence) or isinstance(messages, (str, bytes)) or not messages:
        raise ValueError("A prompt must return a nonempty sequence of text messages")
    result = []
    for message in messages:
        if not isinstance(message, Mapping) or set(message) != {"role", "content"}:
            raise ValueError("Each prompt message must contain only role and content")
        role, content = message["role"], message["content"]
        if role not in ("system", "user", "assistant"):
            raise ValueError("A prompt message role must be system, user or assistant")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("A prompt message must have nonempty text content")
        result.append({"role": role, "content": content})
    return result


_Execute = Callable[[Messages, bool], Mapping[str, str]]
_Prepare = Callable[[tuple[Passage, ...]], tuple[Messages, _Execute]]


class PreparedTextStep:
    """An inspectable request bound to a particular batch and selection."""

    def __init__(
        self, batch: tuple[Passage, ...], selected: tuple[Passage, ...], prepare: _Prepare
    ) -> None:
        self._batch = batch
        self._selected = selected
        self._messages, self._execute = prepare(selected)

    @property
    def messages(self) -> Messages:
        """Return a copy of the first provider messages, or [] if no inference is needed."""
        return [dict(message) for message in self._messages]

    def run(self, *, messages: Sequence[Mapping[str, str]] | None = None) -> tuple[Passage, ...]:
        """Use the frozen request, or explicitly send an edited one-shot replacement."""
        if messages is not None and not self._messages:
            raise ValueError("There is no model request to edit for this selection")
        sent = self.messages if messages is None else _checked_messages(messages)
        return _merge(self._batch, self._selected, self._execute(sent, messages is not None))


class ModelTextStep:
    """A text step usable with apply_step or independently via prepare(...).run()."""

    def __init__(self, prepare: _Prepare) -> None:
        self._prepare = prepare

    def prepare(
        self, passages: Iterable[Passage], *, only: Collection[str] | None = None
    ) -> PreparedTextStep:
        batch, selected = _select(passages, only)
        return PreparedTextStep(batch, selected, self._prepare)

    def __call__(self, batch: tuple[Passage, ...]) -> Mapping[str, str]:
        # apply_step owns the outer selection/merge; there is no second publication here.
        messages, execute = self._prepare(batch)
        return execute(messages, False)

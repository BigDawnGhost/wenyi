"""Explicit batch inputs and translate/polish results without formal state mutation."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from wenyi_core import Polisher, Translator
from wenyi_core.models import GlossaryTerm, Segment
from wenyi_core.text.tokens import count_tokens, group_by_budget


@dataclass(frozen=True)
class BatchPlan:
    """Capture the source positions and context used for exactly one serial batch."""

    chapter: int
    start_index: int
    segment_indices: tuple[int, ...]
    sources: tuple[str, ...]
    terms: tuple[GlossaryTerm, ...]
    context: str
    style: str
    book_synopsis: str
    chapter_digest: str
    annotation_contexts: list[list[dict[str, str]]]
    next_source: str
    allow_empty_translations: bool = False

    @classmethod
    def capture(
        cls,
        chapter: int,
        start_index: int,
        segments: list[Segment],
        terms: list[GlossaryTerm],
        context: str,
        style: str,
        book_synopsis: str,
        chapter_digest: str,
        annotation_contexts: list[list[dict[str, str]]],
        next_source: str,
        *,
        allow_empty_translations: bool = False,
    ) -> BatchPlan:
        """Detach mutable term and annotation metadata from subsequent chapter updates."""
        return cls(
            chapter,
            start_index,
            tuple(s.index for s in segments),
            tuple(s.source for s in segments),
            tuple(deepcopy(terms)),
            context,
            style,
            book_synopsis,
            chapter_digest,
            deepcopy(annotation_contexts),
            next_source,
            allow_empty_translations,
        )


@dataclass(frozen=True)
class BatchResult:
    targets: tuple[str, ...]
    before_polish: tuple[str | None, ...]
    precision_key: str | None = None


class TranslationBatchExecutor:
    def __init__(self, translator: Translator, polisher: Polisher):
        self._translator = translator
        self._polisher = polisher

    def execute(self, plan: BatchPlan, *, polish: bool) -> BatchResult:
        """Translate and optionally polish; the chapter service alone applies the result."""
        draft = self._translator.draft(
            plan.sources,
            references=plan.annotation_contexts,
            glossary=plan.terms,
            style=plan.style,
            context=plan.context,
            following=plan.next_source,
            synopsis=plan.book_synopsis,
            digest=plan.chapter_digest,
            allow_empty=plan.allow_empty_translations,
        )
        if not polish:
            return BatchResult(draft.targets, (None,) * len(draft.targets))
        polished = self._polisher.refine(
            draft, plan.sources, glossary=plan.terms, style=plan.style, following=plan.next_source
        )
        return BatchResult(tuple(polished), draft.targets)


def resume_batches(segments: list[Segment], max_tokens: int) -> list[list[Segment]]:
    """Split token-budget batches again at completed/pending boundaries.
    A changed budget may mix saved translations and unset targets in one batch. Group by
    completion state to translate only missing paragraphs and avoid overwriting confirmed
    content. A saved blank string is complete; only None means pending.
    """
    batches: list[list[Segment]] = []
    for raw_batch in group_by_budget(
        segments, max_tokens, size=lambda segment: count_tokens(segment.source)
    ):
        current: list[Segment] = []
        current_done: bool | None = None
        for segment in raw_batch:
            done = segment.target is not None
            if current and done != current_done:
                batches.append(current)
                current = []
            current.append(segment)
            current_done = done
        if current:
            batches.append(current)
    return batches

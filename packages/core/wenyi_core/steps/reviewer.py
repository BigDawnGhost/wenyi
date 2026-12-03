"""Find errors in finished translations, check the findings and correct them."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from ..concurrency import parallel
from ..config import Config
from ..i18n.policy.models import content_hash
from ..llm.base import LLMClient
from ..models.document import Chapter, Segment
from ..models.glossary import GlossaryTerm
from ..review.conflicts import (
    apply_review_arbitrations,
    build_conflict_groups,
    normalize_review_issues,
)
from ..review.contracts import EvidenceQueries, ReviewTrace
from ..review.evidence import BookEvidenceIndex
from ..review.models import ReviewLoopOutcome, SegmentRef
from ..text.markers import mark_pair, mark_revision
from ..text.richtext import RichText
from ..text.ruby import present_readings
from ..text.tokens import count_tokens
from ..text.units import Unit, as_translation, unit_list
from .agents.prompts import readonly_object_context
from .agents.review_arbiter import ReviewConflictArbiter
from .agents.review_fixer import ProvisionalPatch, ReviewFixer, ReviewFixerProtocolError
from .agents.review_loop import ReviewAgentLoop
from .agents.reviewer import Reviewer as ReviewerAgent
from .agents.reviewer import ReviewOutputError, ReviewResult
from .base import ModelStep, TermsLike, term_list

__all__ = [
    "EvidenceReviewer",
    "Issue",
    "ProvisionalPatch",
    "ReviewFixerProtocolError",
    "ReviewOutputError",
    "ReviewResult",
    "Reviewer",
    "Reviser",
]

_LOGGER = logging.getLogger(__name__)
_EVIDENCE_CHUNK_TOKENS = 2000


@dataclass(frozen=True)
class Issue:
    """One finding. ``index`` is the unit's position in the sequence that was reviewed.

    ``type`` is ``missing``, ``added``, ``mistranslation``, ``terminology`` or ``pronoun``.
    ``verified`` is True once EvidenceReviewer confirmed the finding; ``evidence`` then names
    the passages that support it.
    """

    index: int
    type: str
    detail: str
    suggestion: str
    evidence: tuple[str, ...] = ()
    verified: bool = False


class Reviewer(ModelStep):
    """Compare translations with their source, paragraph by paragraph."""

    _agent_types = (ReviewerAgent,)
    _templates = ("reviewer_system",)
    _contract = "review_contract"
    _agents: tuple[ReviewerAgent]

    def review(self, units: Iterable[Unit], *, glossary: TermsLike = ()) -> list[Issue]:
        """Return the issues found in translated units, ordered by position.

        Nothing is corrected. Raises ``ReviewOutputError`` if the reply is incomplete, so an
        unreviewed passage never looks like a clean one; reviewing fewer units usually helps.
        """
        marked = [
            mark_pair(*_pair(unit), f"u{index}") for index, unit in enumerate(unit_list(units))
        ]
        result = self.scan(
            [source.text for source, _ in marked],
            [target.text for _, target in marked],
            term_list(glossary),
            object_contexts=[source.references() for source, _ in marked],
        )

        def readable(index: int, text: str) -> str:
            source, target = marked[index]
            return target.readable(source.readable(text))

        return sorted(
            (
                Issue(
                    issue["index"],
                    issue["type"],
                    readable(issue["index"], issue["detail"]),
                    readable(issue["index"], issue["suggestion"]),
                )
                for issue in result.issues
            ),
            key=lambda issue: issue.index,
        )

    def scan(
        self,
        sources: list[str],
        targets: list[str],
        glossary: TermsLike = (),
        *,
        trace: Callable[[str, dict[str, Any]], None] | None = None,
        object_contexts: list[list[dict[str, str]]] | None = None,
    ) -> ReviewResult:
        """Review plain paragraph pairs in one request, for workflows with their own records."""
        shown, references = self._shown_all(sources, object_contexts)
        return self._agents[0].review_result(
            shown, targets, term_list(glossary), trace=trace, object_contexts=references
        )

    @staticmethod
    def reference_prompt(object_contexts: list[list[dict[str, str]]] | None) -> str:
        """Return the exact object reference text of a request, to identify cached reviews."""
        return readonly_object_context(object_contexts)


class Reviser(ModelStep):
    """Rewrite the paragraphs that have confirmed issues and leave all others untouched."""

    _agent_types = (ReviewFixer,)
    _templates = ("review_fixer_system",)
    _agents: tuple[ReviewFixer]

    @classmethod
    def from_config(
        cls, llm: LLMClient, config: Config, *, operation: str = "review.fix"
    ) -> Reviser:
        step = cls.__new__(cls)
        step._bind(llm, config)
        step._agents = (ReviewFixer(llm, config, operation=operation),)
        return step

    def revise(
        self,
        units: Iterable[Unit],
        issues: Iterable[Issue],
        *,
        glossary: TermsLike = (),
        style: str = "",
        synopsis: str = "",
        max_workers: int = 4,
    ) -> list[RichText]:
        """Return every unit's output, corrected where an issue points at it.

        A reply that breaks the correction protocol, such as one that drops dialogue quotes,
        is logged and the previous translation kept. Changed wording makes styles
        ``unresolved``; run the Aligner on the result. If a request fails, the corrections of
        this call are lost, so pass a batch rather than a whole book.
        """
        items = unit_list(units)
        results = [unit.output for unit in items]
        grouped: dict[int, list[Issue]] = {}
        for issue in issues:
            if not 0 <= issue.index < len(items):
                raise ValueError(f"Issue index {issue.index} is outside the {len(items)} units")
            grouped.setdefault(issue.index, []).append(issue)
        terms = term_list(glossary)

        def revise_one(index: int) -> RichText | None:
            source, target = mark_pair(items[index].text, results[index], f"u{index}")
            nearby = [
                (str(items[near].text), str(results[near]))
                for near in (index - 1, index + 1)
                if 0 <= near < len(items) and items[near].group == items[index].group
            ]
            try:
                patch = self.propose(
                    1,
                    f"unit-{index}",
                    0,
                    index,
                    source.text,
                    target.text,
                    [
                        {
                            "issue_id": f"issue-{number}",
                            "type": issue.type,
                            "detail": issue.detail,
                            "suggestion": issue.suggestion,
                        }
                        for number, issue in enumerate(grouped[index])
                    ],
                    style=style,
                    book_synopsis=synopsis,
                    relevant_glossary=terms,
                    nearby_pairs=nearby,
                    object_contexts=[source.references()],
                )
            except ReviewFixerProtocolError as error:
                _LOGGER.warning("Kept the translation of unit %d: %s", index, error)
                return None
            # Accept markers of either side: the translation may hold objects the source lacks.
            revised = mark_revision(source, target).restore([patch.after], ())
            return as_translation(revised, items[index].text)

        todo = []
        for index in sorted(grouped):
            _, before = _pair(items[index])
            if before.text.strip():
                todo.append(index)
            else:
                _LOGGER.warning("Cannot correct unit %d: its translation is empty", index)
        for index, revised in parallel(revise_one, todo, max_workers=max_workers):
            if revised is not None:
                results[index] = revised
        return results

    def propose(
        self,
        round_number: int,
        segment_ref: str,
        chapter: int,
        index: int,
        source: str,
        current_target: str,
        issues: Sequence[Mapping[str, Any]],
        **context: Any,
    ) -> ProvisionalPatch:
        """Propose one text-level patch bound to the exact translation it replaces."""
        [shown], references = self._shown_all([source], context.get("object_contexts"))
        if references is not None:
            context["object_contexts"] = references
        if "nearby_pairs" in context:
            context["nearby_pairs"] = [
                (self._shown(text), target) for text, target in context["nearby_pairs"]
            ]
        return self._agents[0].propose(
            round_number,
            segment_ref,
            chapter,
            index,
            shown,
            current_target,
            issues,
            **context,
        )

    @staticmethod
    def target_hash(target: str) -> str:
        """Return the identity a patch records for the translation it was made from."""
        return ReviewFixer.target_hash(target)


class EvidenceReviewer(ModelStep):
    """Check findings against the whole translated work before anyone acts on them.

    For each finding the model may look up other occurrences, terms and neighboring passages.
    It confirms or dismisses the finding, and contradictory suggestions for one name or
    expression are settled together.
    """

    _agent_types = ()
    _templates = ("review_agent_system", "review_arbiter_system")

    _operation = "review.verify"

    @classmethod
    def from_config(
        cls, llm: LLMClient, config: Config, *, operation: str = "review.verify"
    ) -> EvidenceReviewer:
        step = cls.__new__(cls)
        step._bind(llm, config)
        step._operation = operation
        return step

    def verify(
        self,
        units: Iterable[Unit],
        issues: Iterable[Issue],
        *,
        glossary: TermsLike = (),
        synopsis: str = "",
        max_workers: int = 4,
        cache: MutableMapping[str, Any] | None = None,
    ) -> list[Issue]:
        """Return the issues that were not dismissed, in order.

        ``units`` is the whole work, and issue positions refer to it; ``Batch.positions``
        converts the positions of a batch. An issue that could not be checked, because the
        model gave no usable decision, is returned as it was, with ``verified=False``. Pass
        ``project.data`` as ``cache`` to keep finished checks if a later request fails.
        """
        items = unit_list(units)
        chapters, places = _as_chapters(items)
        terms = term_list(glossary)
        evidence = BookEvidenceIndex(
            chapters,
            terms,
            {"book_synopsis": synopsis} if synopsis else {},
            source_lang=self._config.source_lang,
        )
        spans = {
            (chapter.index, start): end
            for chapter in chapters
            for start, end in _chunks([segment.source for segment in chapter.segments])
        }
        unchecked: list[Issue] = []
        jobs: dict[tuple[int, int], list[Issue]] = {}
        for issue in sorted(issues, key=lambda issue: issue.index):
            if not 0 <= issue.index < len(items):
                raise ValueError(f"Issue index {issue.index} is outside the {len(items)} units")
            if issue.index not in places:
                unchecked.append(issue)  # No source text, so nothing to look up.
                continue
            chapter, position = places[issue.index]
            start = max(begin for at, begin in spans if at == chapter and begin <= position)
            jobs.setdefault((chapter, start), []).append(issue)

        def check(job: tuple[int, int]) -> dict[str, Any]:
            chapter, start = job
            segments = chapters[chapter].segments[start : spans[job]]
            outcome = self.review_chunk(
                evidence,
                _NoTrace(),
                chapter=chapter,
                chunk_base=start,
                sources=[segment.source for segment in segments],
                targets=[segment.target or "" for segment in segments],
                initial_issues=[
                    {
                        "index": places[issue.index][1] - start,
                        "type": issue.type,
                        "detail": issue.detail,
                        "suggestion": issue.suggestion,
                    }
                    for issue in jobs[job]
                ],
            )
            return {"issues": outcome.issues, "failed": outcome.fallback_reason}

        saved: MutableMapping[str, Any] = {} if cache is None else cache
        scope = [
            [(segment.source, segment.target) for c in chapters for segment in c.segments],
            [asdict(term) for term in terms],
            synopsis,
            self._config.language_policy("review").fingerprint,
        ]
        keys = {
            job: f"verified/{content_hash([scope, job, [asdict(i) for i in found]])}"
            for job, found in jobs.items()
        }
        todo = [job for job in jobs if keys[job] not in saved]
        for job, outcome in parallel(check, todo, max_workers=max_workers):
            if not outcome["failed"]:
                saved[keys[job]] = outcome
        raw: list[dict[str, Any]] = []
        for job, found in jobs.items():
            if (outcome := saved.get(keys[job])) is None:
                _LOGGER.warning("Could not verify %d findings: no usable decision", len(found))
                unchecked += found
                continue
            raw += [
                {
                    **issue,
                    "chapter": job[0],
                    "index": job[1] + issue["index"],
                    # Contradictions are looked for between blocks; one block agrees with itself.
                    "_chunk_id": f"{job[0]}:{job[1]}",
                }
                for issue in outcome["issues"]
            ]
        confirmed = normalize_review_issues(raw, evidence)
        decisions = [
            decision
            for _, decision in parallel(
                lambda group: self.arbitrate(evidence, _NoTrace(), group),
                build_conflict_groups(confirmed),
                max_workers=max_workers,
            )
        ]
        settled, _ = apply_review_arbitrations(confirmed, decisions)
        units_at = {place: index for index, place in places.items()}
        verified = [
            Issue(
                units_at[issue["chapter"], issue["index"]],
                issue["type"],
                issue["detail"],
                issue["suggestion"],
                tuple(issue.get("evidence_refs", ())),
                verified=True,
            )
            for issue in settled
        ]
        return sorted((*verified, *unchecked), key=lambda issue: issue.index)

    def review_chunk(
        self, evidence: EvidenceQueries, trace: ReviewTrace, **chunk: Any
    ) -> ReviewLoopOutcome:
        """Verify one block's findings with a workflow's own evidence index and trace."""
        evidence = self._shown_evidence(evidence)
        loop = ReviewAgentLoop(self._llm, self._config, evidence, trace, operation=self._operation)
        chunk["sources"] = [self._shown(source) for source in chunk["sources"]]
        return loop.review_chunk(**chunk)

    def arbitrate(
        self, evidence: EvidenceQueries, trace: ReviewTrace, conflict: dict[str, Any]
    ) -> dict[str, Any]:
        """Recommend one value for contradictory proposals, or leave the conflict unresolved."""
        evidence = self._shown_evidence(evidence)
        return ReviewConflictArbiter(self._llm, self._config, evidence, trace).arbitrate(conflict)

    def _shown_evidence(self, evidence: EvidenceQueries) -> EvidenceQueries:
        show = self._config.show_reading
        return evidence if show is None else _ShownEvidence(evidence, show)


class _ShownEvidence:
    """Look up passages as usual, but show their readings the way the caller wants."""

    def __init__(self, evidence: EvidenceQueries, show: Callable[[str], str]) -> None:
        self._evidence = evidence
        self._show = show

    def execute(self, request: dict[str, Any]) -> dict[str, Any]:
        return self._passages(self._evidence.execute(request))

    def evidence_refs(self, value: Any) -> set[str]:
        return self._evidence.evidence_refs(value)

    def segment_ref(self, chapter: int, text_index: int) -> SegmentRef | None:
        segment = self._evidence.segment_ref(chapter, text_index)
        if segment is None:
            return None
        return replace(segment, source=present_readings(segment.source, [], self._show)[0])

    def object_contexts(
        self, chapter: int, text_index: int, count: int = 1
    ) -> list[list[dict[str, str]]]:
        """Move object offsets along with the shown text."""
        contexts = self._evidence.object_contexts(chapter, text_index, count)
        shown = []
        for index, rows in enumerate(contexts, text_index):
            segment = self._evidence.segment_ref(chapter, index)
            source = "" if segment is None else segment.source
            shown.append(present_readings(source, rows, self._show)[1])
        return shown

    def canonical_term(self, query: str) -> tuple[GlossaryTerm | None, list[str]]:
        return self._evidence.canonical_term(query)

    def _passages(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: present_readings(item, [], self._show)[0]
                if key == "source" and isinstance(item, str)
                else self._passages(item)
                for key, item in value.items()
            }
        return [self._passages(item) for item in value] if isinstance(value, list) else value


class _NoTrace:
    """Nothing to resume: a verification either returns or raises."""

    def load(self, agent_id: str) -> None:
        return None

    def save(self, agent_id: str, snapshot: dict[str, Any]) -> None: ...

    def log_event(self, event: str, **data: Any) -> None: ...


def _pair(unit: Unit) -> tuple[RichText, RichText]:
    if unit.target is None:
        raise ValueError(f"Nothing to review: {str(unit.text)[:40]!r} has no translation")
    return unit.text, unit.target


def _as_chapters(units: list[Unit]) -> tuple[list[Chapter], dict[int, tuple[int, int]]]:
    """Map each group to a chapter; units without source text cannot carry evidence."""
    chapters: dict[str, Chapter] = {}
    places: dict[int, tuple[int, int]] = {}
    for index, unit in enumerate(units):
        source = str(unit.text)
        if not source.strip():
            continue
        chapter = chapters.setdefault(unit.group, Chapter(index=len(chapters), title=unit.group))
        places[index] = (chapter.index, len(chapter.segments))
        target = None if unit.target is None else str(unit.target)
        chapter.segments.append(Segment(index=len(chapter.segments), source=source, target=target))
    return list(chapters.values()), places


def _chunks(sources: list[str]) -> list[tuple[int, int]]:
    chunks = []
    start = used = 0
    for position, source in enumerate(sources):
        size = count_tokens(source)
        if position > start and used + size > _EVIDENCE_CHUNK_TOKENS:
            chunks.append((start, position))
            start, used = position, 0
        used += size
    return [*chunks, (start, len(sources))] if sources else chunks

"""Review and revise in-memory target candidates; never open or publish a project.

Model-backed operations reuse the evidence loop, arbiter, Fixer and blind Reviewer.
Even ``autofix.verify`` and ``autofix.fix`` here are only model routes: they do not
run the book's Autofix planning, recovery, publication or alignment workflow.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal

from ..agents.review_arbiter import ReviewConflictArbiter
from ..agents.review_fixer import ReviewFixer
from ..agents.review_loop import ReviewAgentLoop
from ..agents.reviewer import Reviewer, ReviewOutputError
from ..config import Config
from ..glossary.store import GlossaryStore
from ..llm.base import LLMClient
from ..markup.contexts import annotation_metadata
from ..models.document import Chapter, Segment
from ..review.evidence import BookEvidenceIndex
from ..review.models import (
    CONSISTENCY_KINDS,
    SegmentRef,
    clean_text,
    normalize_value,
    review_candidate_id,
    text_hash,
)
from .steps import Passage
from .terms import GlossaryInput, term_snapshot

if TYPE_CHECKING:
    from .tasks import ChunkScan

__all__ = [
    "Adoption",
    "Arbitration",
    "ConsistencyClaim",
    "Recheck",
    "ReviewCandidate",
    "ReviewEvidence",
    "ReviewGlossaryAlert",
    "TargetCandidate",
    "Verification",
    "adopt_changes",
    "arbitrate_recommendations",
    "candidates_from_scan",
    "propose_fix",
    "recheck_change",
    "verify_candidate",
]


def _identity(prefix: str, *values: object) -> str:
    encoded = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"{prefix}-{text_hash(encoded)}"


def _require_unique(values: Iterable[str], label: str) -> set[str]:
    found: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not value.strip() or value.strip() != value:
            raise ValueError(f"{label} must be nonempty strings without surrounding whitespace")
        if value in found:
            raise ValueError(f"Duplicate {label}: {value!r}")
        found.add(value)
    return found


def _text_projection(chapter: Chapter) -> Chapter:
    """Keep only the fields understood by the evidence index, not the book template."""
    return Chapter(
        index=chapter.index,
        title=chapter.title,
        meta={"source_digest": str(chapter.meta.get("source_digest") or "")},
        segments=[
            Segment(
                index=segment.index,
                source=segment.source,
                target=segment.target,
                cont=segment.cont,
                meta={"annotations": deepcopy(annotation_metadata(segment))},
            )
            for segment in chapter.text_segments
        ],
    )


class ReviewEvidence:
    """A detached source/target snapshot with bounded, read-only evidence queries.

    Standalone passages keep their caller-supplied IDs. ``from_chapters`` uses the
    domain evidence references (``ch0:text0:seg0``, etc.) as IDs. Only the provided
    passages, terms, synopsis, style guide and chapter evidence are available.
    """

    def __init__(
        self,
        passages: Iterable[Passage],
        *,
        glossary_terms: GlossaryInput = (),
        book_synopsis: str = "",
        style_guide: str = "",
        source_lang: str = "auto",
    ) -> None:
        snapshot = tuple(passages)
        if any(
            not isinstance(passage, Passage) or not passage.source.strip() for passage in snapshot
        ):
            raise ValueError("Evidence requires Passage instances with nonempty sources")
        chapters = (
            Chapter(
                index=0,
                segments=[
                    Segment(index=index, source=passage.source, target=passage.target)
                    for index, passage in enumerate(snapshot)
                ],
            ),
        )
        self._initialize(
            chapters, snapshot, glossary_terms, book_synopsis, style_guide, source_lang, None
        )

    @classmethod
    def from_chapters(
        cls,
        chapters: Iterable[Chapter],
        *,
        glossary_terms: GlossaryInput = (),
        book_synopsis: str = "",
        style_guide: str = "",
        source_lang: str = "auto",
        annotation_context_registry: dict[str, Any] | None = None,
    ) -> ReviewEvidence:
        """Capture chapter positions, nonblank source/target pairs and read-only object context."""
        instance = cls.__new__(cls)
        instance._initialize(
            tuple(_text_projection(chapter) for chapter in chapters),
            None,
            glossary_terms,
            book_synopsis,
            style_guide,
            source_lang,
            deepcopy(annotation_context_registry),
        )
        return instance

    def _initialize(
        self,
        chapters: tuple[Chapter, ...],
        passages: tuple[Passage, ...] | None,
        glossary_terms: GlossaryInput,
        book_synopsis: str,
        style_guide: str,
        source_lang: str,
        annotation_context_registry: dict[str, Any] | None,
    ) -> None:
        if len({chapter.index for chapter in chapters}) != len(chapters):
            raise ValueError("Duplicate chapter index in evidence")
        for chapter in chapters:
            indices = {segment.index for segment in chapter.segments}
            if len(indices) != len(chapter.segments):
                raise ValueError(f"Duplicate segment index in chapter {chapter.index}")
            if chapter.index < 0 or any(index < 0 for index in indices):
                raise ValueError("Chapter and segment indices must be nonnegative")

        self._chapters = chapters
        self._terms = list(term_snapshot(glossary_terms))
        _require_unique((term.source for term in self._terms), "glossary source")
        self._analysis = {"book_synopsis": book_synopsis, "style_guide": style_guide}
        self._object_registry = annotation_context_registry
        self._index = BookEvidenceIndex(
            list(chapters),
            self._terms,
            self._analysis,
            source_lang=source_lang,
            annotation_context_registry=annotation_context_registry,
        )
        if passages is None:
            segments = (segment for chapter in chapters for segment in chapter.segments)
            passages = tuple(
                Passage(ref.ref, ref.source, segment.target)
                for ref, segment in zip(self._index.segments, segments, strict=True)
            )
        _require_unique((passage.id for passage in passages), "passage ID")
        self._passages = passages
        self._by_id = {
            passage.id: (passage, ref)
            for passage, ref in zip(self._passages, self._index.segments, strict=True)
        }

    @property
    def passages(self) -> tuple[Passage, ...]:
        """Return the unchanged passages in their original order, including None targets."""
        return self._passages

    def query(
        self,
        tool: Literal["glossary_term", "term_occurrences", "segment_context", "book_context"],
        **arguments: Any,
    ) -> dict[str, Any]:
        """Run a domain evidence query and return a detached, bounded result."""
        return self._index.execute({"request_id": "query", "tool": tool, "arguments": arguments})

    def _match(self, expected: Passage) -> SegmentRef:
        actual, segment = self._by_id.get(expected.id, (None, None))
        if segment is None:
            raise ValueError(f"Unknown passage ID: {expected.id!r}")
        if actual != expected:
            raise ValueError(f"Stale source or target for passage {expected.id!r}")
        return segment

    def _match_change(self, change: TargetCandidate) -> SegmentRef:
        segment = self._match(change.passage)
        (objects,) = self._index.object_contexts(segment.chapter, segment.text_index)
        for reference in objects:
            marker = reference["marker"]
            if change.replacement.count(marker) != segment.target.count(marker):
                raise ValueError("Replacement changes an immutable object marker count")
        return segment

    def _shadow(self, change: TargetCandidate, segment: SegmentRef) -> ReviewEvidence:
        # Build a new baseline, not a BookEvidenceIndex target_override: the latter
        # exposes the old target in segment-context results and is not blind.
        shadow = replace(change.passage, target=change.replacement)
        chapters = list(self._chapters)
        for pos, chapter in enumerate(chapters):
            if chapter.index == segment.chapter:
                segments = list(chapter.segments)
                segments[segment.text_index] = segments[segment.text_index].model_copy(
                    update={"target": shadow.target}
                )
                chapters[pos] = chapter.model_copy(update={"segments": segments})
                break
        result = type(self).__new__(type(self))
        result._initialize(
            tuple(chapters),
            tuple(shadow if item.id == shadow.id else item for item in self.passages),
            self._terms,
            self._analysis["book_synopsis"],
            self._analysis["style_guide"],
            self._index.source_lang,
            self._object_registry,
        )
        return result


@dataclass(frozen=True)
class ConsistencyClaim:
    """A recommendation for one term, pronoun or fixed expression."""

    kind: Literal["term", "pronoun", "fixed"]
    subject_source: str
    proposed_value: str

    def __post_init__(self) -> None:
        if self.kind not in CONSISTENCY_KINDS or not all(
            clean_text(value) for value in (self.subject_source, self.proposed_value)
        ):
            raise ValueError("Invalid consistency claim")

    def _payload(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "subject_source": self.subject_source.strip(),
            "proposed_value": self.proposed_value.strip(),
        }


@dataclass(frozen=True)
class ReviewCandidate:
    """An issue bound to the exact source and old target that were reviewed."""

    issue_id: str
    passage: Passage
    type: str
    detail: str
    suggestion: str
    consistency: ConsistencyClaim | None = field(default=None, kw_only=True)
    evidence_refs: tuple[str, ...] = field(default=(), kw_only=True)

    def __post_init__(self) -> None:
        _require_unique((self.issue_id,), "issue ID")
        if not isinstance(self.passage, Passage) or self.passage.target is None:
            raise ValueError("A review candidate requires a passage with an existing target")
        if not all(clean_text(value) for value in (self.type, self.detail, self.suggestion)):
            raise ValueError("An issue type, detail and suggestion are required")
        if self.consistency is not None and not isinstance(self.consistency, ConsistencyClaim):
            raise TypeError("consistency must be a ConsistencyClaim")
        object.__setattr__(self, "evidence_refs", tuple(self.evidence_refs))
        _require_unique(self.evidence_refs, "evidence ref")


@dataclass(frozen=True)
class TargetCandidate:
    """A proposed complete replacement, not an accepted or published translation."""

    passage: Passage
    replacement: str
    issue_ids: tuple[str, ...] = field(default=(), kw_only=True)

    def __post_init__(self) -> None:
        if not isinstance(self.passage, Passage) or self.passage.target is None:
            raise ValueError("A target candidate requires an exact expected old target")
        if not isinstance(self.replacement, str) or self.replacement == self.passage.target:
            raise ValueError("A replacement must be a string different from the old target")
        object.__setattr__(self, "issue_ids", tuple(self.issue_ids))
        _require_unique(self.issue_ids, "issue ID")

    @property
    def id(self) -> str:
        """Bind a decision ID to the location, both inputs and exact replacement text."""
        return _identity(
            "target", self.passage.id, self.passage.source, self.passage.target, self.replacement
        )


@dataclass(frozen=True)
class Verification:
    """A single verification result; inconclusive never means confirmed or dismissed."""

    candidate: ReviewCandidate
    status: Literal["confirmed", "dismissed", "inconclusive"]
    reason: str = ""
    additional_issues: tuple[ReviewCandidate, ...] = ()


@dataclass(frozen=True)
class Arbitration:
    """Read-only advice about competing consistency claims, not a target or glossary edit."""

    conflict_id: str
    status: Literal["suggested", "unresolved"]
    recommended_value: str
    reason: str
    supported_issue_ids: tuple[str, ...]
    rejected_issue_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class ReviewGlossaryAlert:
    """A reviewer observation about a supplied glossary note, not an issue to auto-fix."""

    passage_id: str
    term: str
    stored_target: str
    note: str
    detail: str


@dataclass(frozen=True)
class Recheck:
    """Blind review of the proposed text; no issues reported is not proof of correctness."""

    change_id: str
    status: Literal["issues_found", "no_issues_reported", "inconclusive"]
    issues: tuple[ReviewCandidate, ...] = ()
    glossary_alerts: tuple[ReviewGlossaryAlert, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class Adoption:
    """The caller's decisions on target candidates, without applying or publishing them."""

    accepted: tuple[TargetCandidate, ...]
    rejected: tuple[TargetCandidate, ...]
    pending: tuple[TargetCandidate, ...]


VerifyFn = Callable[[ReviewEvidence, ReviewCandidate], Verification]
EditorFn = Callable[[ReviewEvidence, Passage, tuple[ReviewCandidate, ...]], str | None]
RecheckFn = Callable[[ReviewEvidence, Passage], Iterable[ReviewCandidate]]


class _MemoryTrace:
    """Implement the Review trace port for just one conversation; never replay across inputs."""

    def __init__(self) -> None:
        self._snapshots: dict[str, dict[str, Any]] = {}

    def load(self, agent_id: str) -> dict[str, Any] | None:
        return deepcopy(self._snapshots.get(agent_id))

    def save(self, agent_id: str, snapshot: dict[str, Any]) -> None:
        self._snapshots[agent_id] = deepcopy(snapshot)

    def log_event(self, event: str, **data: Any) -> None:
        pass  # Standalone calls do not have a book event ledger.


def _issue_from_row(
    passage: Passage, row: Mapping[str, Any], *, issue_id: str | None = None
) -> ReviewCandidate:
    consistency = row.get("consistency")
    return ReviewCandidate(
        issue_id
        or _identity(
            "issue",
            passage.id,
            passage.source,
            passage.target,
            row["type"],
            row["detail"],
            row["suggestion"],
            consistency,
        ),
        passage,
        row["type"],
        row["detail"],
        row["suggestion"],
        consistency=ConsistencyClaim(**consistency) if consistency else None,
        evidence_refs=tuple(row.get("evidence_refs", ())),
    )


def _issue_payload(candidate: ReviewCandidate, segment: SegmentRef) -> dict[str, Any]:
    result = {
        "issue_id": candidate.issue_id,
        "chapter": segment.chapter,
        "index": segment.text_index,
        "type": candidate.type,
        "detail": candidate.detail,
        "suggestion": candidate.suggestion,
        "evidence_refs": list(candidate.evidence_refs),
    }
    if candidate.consistency is not None:
        result["consistency"] = candidate.consistency._payload()
    return result


def _check_issues(
    evidence: ReviewEvidence, candidates: Iterable[ReviewCandidate]
) -> tuple[ReviewCandidate, ...]:
    issues = tuple(candidates)
    if any(not isinstance(issue, ReviewCandidate) for issue in issues):
        raise TypeError("Expected ReviewCandidate instances")
    _require_unique((candidate.issue_id for candidate in issues), "issue ID")
    for issue in issues:
        evidence._match(issue.passage)
    return issues


def candidates_from_scan(scan: ChunkScan) -> tuple[ReviewCandidate, ...]:
    """Bind ModelTasks.scan_chunk issue rows to the original passage IDs and text.

    Glossary alerts are not repair guidance. Duplicate or inconsistent issue rows
    are rejected rather than guessed, renumbered or silently dropped.
    """
    _require_unique((passage.id for passage in scan.passages), "passage ID")
    issues = []
    for row in scan.issues:
        index = row["index"]
        if type(index) is not int or not 0 <= index < len(scan.passages):
            raise ValueError("Invalid scan issue index")
        passage = scan.passages[index]
        if row["passage_id"] != passage.id:
            raise ValueError("Scan issue passage ID does not match its index")
        issues.append(_issue_from_row(passage, row))
    _require_unique((candidate.issue_id for candidate in issues), "issue ID")
    return tuple(issues)


def _require_model(
    config: Config | None, client: LLMClient | None, *, custom: bool = False
) -> tuple[Config, LLMClient] | None:
    if custom:
        if config is not None or client is not None:
            raise ValueError("Supply a custom function or config and client, not both")
        return None
    if config is None or client is None:
        raise ValueError("A model-backed operation requires explicit config and client")
    return config, client


def verify_candidate(
    evidence: ReviewEvidence,
    candidate: ReviewCandidate,
    *,
    config: Config | None = None,
    client: LLMClient | None = None,
    operation: Literal["review.verify", "autofix.verify"] = "review.verify",
    reviewer: VerifyFn | None = None,
) -> Verification:
    """Verify one supplied issue with bounded evidence, or call a custom reviewer.

    The verified recommendation, if confirmed, can be passed to ``propose_fix``.
    A fallback is inconclusive and does not make the original issue verified.
    """
    if operation not in ("review.verify", "autofix.verify"):
        raise ValueError(f"Unsupported verification operation: {operation!r}")
    segment = evidence._match(candidate.passage)
    model = _require_model(config, client, custom=reviewer is not None)
    if model is None:
        assert reviewer is not None
        result = reviewer(evidence, candidate)
        if (
            not isinstance(result, Verification)
            or result.status not in ("confirmed", "dismissed", "inconclusive")
            or not isinstance(result.candidate, ReviewCandidate)
            or result.candidate.issue_id != candidate.issue_id
            or result.candidate.passage != candidate.passage
            or (result.status != "confirmed" and not clean_text(result.reason))
        ):
            raise ValueError("Custom verification must return a verdict for the supplied issue")
        additional = _check_issues(evidence, result.additional_issues)
        if any(item.passage != candidate.passage for item in additional):
            raise ValueError("Custom verification issues must refer to the supplied passage")
        _require_unique((item.issue_id for item in (result.candidate, *additional)), "issue ID")
        return replace(result, additional_issues=additional)

    model_config, model_client = model
    loop = ReviewAgentLoop(
        model_client, model_config, evidence._index, _MemoryTrace(), operation=operation
    )
    payload = _issue_payload(candidate, segment)
    outcome = loop.review_chunk(
        chapter=segment.chapter,
        chunk_base=segment.text_index,
        sources=[segment.source],
        targets=[segment.target],
        initial_issues=[{**payload, "index": 0}],
    )
    if outcome.fallback_reason:
        return Verification(candidate, "inconclusive", outcome.fallback_reason)

    expected_id = review_candidate_id(segment.chapter, segment.text_index, 0)
    additional = tuple(
        _issue_from_row(candidate.passage, row)
        for row in outcome.issues
        if row.get("candidate_id") is None
    )
    for row in outcome.dismissed:
        if row["candidate_id"] == expected_id:
            _require_unique((item.issue_id for item in additional), "issue ID")
            dismissed = replace(candidate, evidence_refs=tuple(row["evidence_refs"]))
            return Verification(dismissed, "dismissed", row["reason"], additional)
    verified = next(row for row in outcome.issues if row.get("candidate_id") == expected_id)
    _require_unique(
        (_issue_from_row(candidate.passage, row).issue_id for row in outcome.issues),
        "verified issue",
    )
    _require_unique((item.issue_id for item in (candidate, *additional)), "issue ID")
    return Verification(
        _issue_from_row(candidate.passage, verified, issue_id=candidate.issue_id),
        "confirmed",
        additional_issues=additional,
    )


def _consistency_key(evidence: ReviewEvidence, claim: ConsistencyClaim) -> tuple[str, str]:
    term, ambiguous = evidence._index.canonical_term(claim.subject_source)
    if ambiguous:
        raise ValueError(f"Ambiguous consistency subject: {claim.subject_source!r}")
    return claim.kind, f"glossary:{term.source}" if term else normalize_value(claim.subject_source)


def arbitrate_recommendations(
    evidence: ReviewEvidence,
    candidates: Iterable[ReviewCandidate],
    *,
    config: Config,
    client: LLMClient,
) -> Arbitration:
    """Ask the domain arbiter to choose among distinct claims for one consistency subject.

    Matching aliases resolve only through the supplied glossary; unresolved or
    ambiguous claims do not become editing instructions. Select what to fix separately.
    """
    issues = _check_issues(evidence, candidates)
    if len(issues) < 2:
        raise ValueError("Arbitration requires at least two competing recommendations")
    keys, values, rows = set(), set(), []
    for issue in issues:
        claim = issue.consistency
        if claim is None:
            raise ValueError("Arbitration requires explicit consistency claims")
        key = _consistency_key(evidence, claim)
        keys.add(key)
        values.add(normalize_value(claim.proposed_value))
        rows.append(_issue_payload(issue, evidence._match(issue.passage)))
    if len(keys) != 1 or len(values) < 2:
        raise ValueError("Arbitration requires distinct values for one consistency subject")
    consistency_key = ":".join(keys.pop())
    conflict = {
        "conflict_id": _identity(
            "conflict",
            consistency_key,
            sorted(
                (issue.issue_id, issue.passage.id, issue.consistency.proposed_value)
                for issue in issues
                if issue.consistency is not None
            ),
        ),
        "consistency_key": consistency_key,
        "issues": rows,
    }
    result = ReviewConflictArbiter(client, config, evidence._index, _MemoryTrace()).arbitrate(
        conflict
    )
    return Arbitration(
        result["conflict_id"],
        result["status"],
        result["recommended_value"] if result["status"] == "suggested" else "",
        result["reason"],
        tuple(result["supported_issue_ids"]),
        tuple(result["rejected_issue_ids"]),
        tuple(result["evidence_refs"]),
    )


def propose_fix(
    evidence: ReviewEvidence,
    candidates: Iterable[ReviewCandidate],
    *,
    config: Config | None = None,
    client: LLMClient | None = None,
    operation: Literal["review.fix", "autofix.fix"] = "review.fix",
    editor: EditorFn | None = None,
) -> TargetCandidate | None:
    """Propose one passage replacement from caller-selected issues; never verify or adopt it.

    The official Fixer requires a nonblank old target and returns a complete patch
    or raises a protocol error. A custom editor returns replacement text or None
    to decline without proposing a change.
    """
    if operation not in ("review.fix", "autofix.fix"):
        raise ValueError(f"Unsupported fix operation: {operation!r}")
    issues = _check_issues(evidence, candidates)
    if not issues or len({issue.passage.id for issue in issues}) != 1:
        raise ValueError("A fix requires issues for exactly one passage")
    consistency_values: dict[tuple[str, str], str] = {}
    for issue in issues:
        if (claim := issue.consistency) is not None:
            key = _consistency_key(evidence, claim)
            value = normalize_value(claim.proposed_value)
            if consistency_values.setdefault(key, value) != value:
                raise ValueError("Select a recommendation before proposing a fix")

    passage = issues[0].passage
    segment = evidence._match(passage)
    model = _require_model(config, client, custom=editor is not None)
    if model is None:
        assert editor is not None
        replacement = editor(evidence, passage, issues)
        if replacement is None:
            return None
    else:
        model_config, model_client = model
        context = evidence._index.segment_context(
            {"chapter": segment.chapter, "index": segment.text_index, "before": 4, "after": 4}
        )["segments"]
        patch = ReviewFixer(model_client, model_config, operation=operation).propose(
            1,
            segment.ref,
            segment.chapter,
            segment.text_index,
            segment.source,
            segment.target,
            [_issue_payload(issue, segment) for issue in issues],
            style=evidence._analysis["style_guide"],
            book_synopsis=evidence._analysis["book_synopsis"],
            chapter_digest=evidence._index.chapter_digests.get(segment.chapter, ""),
            nearby_pairs=[
                (row["source"], row["target"]) for row in context if row["ref"] != segment.ref
            ],
            relevant_glossary=GlossaryStore.terms_in(
                evidence._terms, "\n".join(row["source"] for row in context)
            ),
            object_contexts=evidence._index.object_contexts(segment.chapter, segment.text_index),
        )
        replacement = patch.after
    change = TargetCandidate(
        passage, replacement, issue_ids=tuple(issue.issue_id for issue in issues)
    )
    evidence._match_change(change)
    return change


def recheck_change(
    evidence: ReviewEvidence,
    change: TargetCandidate,
    *,
    config: Config | None = None,
    client: LLMClient | None = None,
    reviewer: RecheckFn | None = None,
) -> Recheck:
    """Blind-check a replacement without the previous target, issues or adoption decisions."""
    segment = evidence._match_change(change)
    passage = replace(change.passage, target=change.replacement)
    model = _require_model(config, client, custom=reviewer is not None)
    alerts: tuple[ReviewGlossaryAlert, ...] = ()
    if model is None:
        assert reviewer is not None
        shadow = evidence._shadow(change, segment)
        issues = _check_issues(shadow, reviewer(shadow, passage))
        if any(item.passage != passage for item in issues):
            raise ValueError("Custom recheck issues must refer only to the replacement passage")
    else:
        model_config, model_client = model
        try:
            result = Reviewer(model_client, model_config).review_result(
                [passage.source],
                [change.replacement],
                GlossaryStore.terms_in(evidence._terms, passage.source),
                object_contexts=evidence._index.object_contexts(
                    segment.chapter, segment.text_index
                ),
                recheck=True,
            )
        except ReviewOutputError as error:
            return Recheck(change.id, "inconclusive", reason=error.reason)
        issues = tuple(_issue_from_row(passage, row) for row in result.issues)
        _require_unique((item.issue_id for item in issues), "issue ID")
        alerts = tuple(
            ReviewGlossaryAlert(
                passage.id, row["term"], row["stored_target"], row["note"], row["detail"]
            )
            for row in result.glossary_alerts
        )
    return Recheck(
        change.id, "issues_found" if issues or alerts else "no_issues_reported", issues, alerts
    )


def adopt_changes(
    evidence: ReviewEvidence,
    changes: Iterable[TargetCandidate],
    *,
    accept: Iterable[str] = (),
    reject: Iterable[str] = (),
) -> Adoption:
    """Return explicit decisions in input order; default to report-only (all pending).

    Reject stale inputs, duplicate or unknown decisions, and multiple accepted
    changes for one passage. No model is called, and the snapshot is not changed.
    """
    proposed = tuple(changes)
    if any(not isinstance(change, TargetCandidate) for change in proposed):
        raise TypeError("Adoption takes TargetCandidate instances, not review recommendations")
    ids = _require_unique((change.id for change in proposed), "target candidate ID")
    accepted = _require_unique((accept,) if isinstance(accept, str) else accept, "accepted ID")
    rejected = _require_unique((reject,) if isinstance(reject, str) else reject, "rejected ID")
    if accepted & rejected:
        raise ValueError("A change cannot be both accepted and rejected")
    if (accepted | rejected) - ids:
        raise ValueError("Unknown target candidate ID in adoption decision")

    kept, declined, pending = [], [], []
    for change in proposed:
        if change.id in accepted:
            evidence._match_change(change)
        else:
            evidence._match(change.passage)
        group = kept if change.id in accepted else declined if change.id in rejected else pending
        group.append(change)
    _require_unique((change.passage.id for change in kept), "accepted passage ID")
    return Adoption(tuple(kept), tuple(declined), tuple(pending))

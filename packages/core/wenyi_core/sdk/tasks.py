"""Standalone model tasks over caller-owned text, without a book or project store."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from typing import Any, TypedDict

from ..agents import prompts
from ..agents.analyzer import Analyzer
from ..agents.annotation_aligner import AnnotationAligner
from ..agents.glossary_extractor import GlossaryExtractor
from ..agents.language_detector import detect_language
from ..agents.precision import PrecisionAgent, PrecisionError, PrecisionInputs
from ..agents.reviewer import Reviewer, ReviewOutputError
from ..agents.synopsis import Synopsizer
from ..agents.title_translator import TitleOutputError, TitleTranslator
from ..agents.translator import Translator
from ..alignment import AlignmentResult, AlignmentUnit
from ..config import Config
from ..i18n.policy.models import Phase, PolicyContext, PolicyPlan
from ..llm.base import LLMClient
from ..llm.factory import build_client
from ..models.glossary import GlossaryTerm
from .languages import LanguagePack, resolve_language_policy
from .steps import Passage, select_passages
from .terms import GlossaryInput, term_snapshot

__all__ = [
    "ChunkGlossaryAlert",
    "ChunkIssue",
    "ChunkScan",
    "ModelTasks",
    "PrecisionError",
    "ReviewOutputError",
    "TitleOutputError",
]


class ChunkIssue(TypedDict):
    """An unverified issue candidate with its local offset and caller-supplied ID."""

    index: int
    passage_id: str
    type: str
    detail: str
    suggestion: str


class ChunkGlossaryAlert(TypedDict):
    """A paragraph-specific check against a supplied glossary note, not a glossary edit."""

    index: int
    passage_id: str
    term: str
    stored_target: str
    note: str
    detail: str


@dataclass(frozen=True)
class ChunkScan:
    """Candidates and exact reviewed passages in input order; not a whole-book Review."""

    passages: tuple[Passage, ...]
    issues: tuple[ChunkIssue, ...] = ()
    glossary_alerts: tuple[ChunkGlossaryAlert, ...] = ()
    repaired: bool = False


def _targets(passages: tuple[Passage, ...]) -> list[str]:
    targets = []
    for passage in passages:
        if passage.target is None:
            raise ValueError(f"Passage {passage.id!r} requires a target, which may be empty")
        targets.append(passage.target)
    return targets


def _text_items(items: Sequence[str]) -> list[str]:
    if isinstance(items, str):
        raise TypeError("Expected a sequence of strings, not a single string")
    texts = list(items)
    if not all(isinstance(item, str) for item in texts):
        raise TypeError("Expected every item to be a string")
    return texts


class ModelTasks:
    """Bind configuration, language direction and the routed or caller-supplied client.

    The binding takes a configuration snapshot and never infers or changes its source
    language. Use detection separately, then construct a binding with the chosen source.
    """

    def __init__(
        self,
        config: Config,
        *,
        client: LLMClient | None = None,
        language_pack: LanguagePack | None = None,
        source: str | None = None,
        target: str | None = None,
    ) -> None:
        bound = config.model_copy(deep=True)
        self._config = bound
        self._language_pack = language_pack
        self._source = source
        self._target = target
        # Invalid explicit language bindings should fail even if the first call is model-free.
        if language_pack is not None or source is not None or target is not None:
            self._policy("translation", "title_translator")
        self._client = client if client is not None else build_client(bound)

    def _policy(self, phase: Phase, *groups: str) -> PolicyPlan:
        config = self._config
        if config.source_lang == "auto":
            raise ValueError("Set an explicit source language before running this standalone task")
        return resolve_language_policy(
            PolicyContext(
                config.source_lang,
                config.target_lang,
                phase=phase,
                task_groups=groups,
                genre=config.prompt_genre,
            ),
            language_pack=self._language_pack,
            source=self._source,
            target=self._target,
        )

    def detect_source_language(self, sample_text: str) -> str:
        """Return a supported language code or ``''``; never rebind this instance."""
        return detect_language(self._client, sample_text)

    def digest_chapter(self, source_text: str) -> str:
        """Return one digest of supplied source text using the agent's ordered map/reduce."""
        agent = Synopsizer(
            self._client,
            self._config,
            language_policy=self._policy("analysis", "chapter_digest"),
        )
        return agent.digest_chapter(source_text)

    def analyze_style(
        self, sample_text: str, *, chapter_digests: Sequence[str] = ()
    ) -> dict[str, Any]:
        """Return normalized style analysis and source character identities, not glossary terms."""
        agent = Analyzer(
            self._client, self._config, language_policy=self._policy("analysis", "analyzer")
        )
        return agent.analyze(sample_text, _text_items(chapter_digests))

    def style_brief(
        self, analysis: dict[str, Any], *, glossary_terms: GlossaryInput | None = None
    ) -> str:
        """Format existing analysis without a model call; optional terms supply the character list."""
        agent = Analyzer(self._client, self._config)
        return agent.style_brief(
            analysis, None if glossary_terms is None else list(term_snapshot(glossary_terms))
        )

    def book_synopsis(
        self,
        chapter_digests: Sequence[str],
        *,
        style_brief: str = "",
        glossary_terms: GlossaryInput = (),
    ) -> str:
        """Synthesize the supplied digests in order, with optional style and term context."""
        agent = Synopsizer(
            self._client,
            self._config,
            language_policy=self._policy("analysis", "book_synopsis"),
        )
        return agent.book_synopsis(
            _text_items(chapter_digests), style_brief, list(term_snapshot(glossary_terms))
        )

    def translate_titles(
        self, titles: Sequence[str], *, glossary_terms: GlossaryInput = ()
    ) -> list[str]:
        """Return titles in input order; blank model titles are not replaced by source text."""
        plan = self._policy("translation", "title_translator")
        items = _text_items(titles)
        if not items:
            return []
        agent = TitleTranslator(self._client, self._config, language_policy=plan)
        glossary = prompts.render_glossary(
            list(term_snapshot(glossary_terms)), source_lang=agent.src, genre=plan.context.genre
        )
        return agent.translate(items, glossary)

    def extract_glossary(
        self,
        passages: Sequence[Passage],
        *,
        only: Collection[str] | None = None,
        glossary_terms: GlossaryInput = (),
    ) -> list[GlossaryTerm]:
        """Extract candidates from aligned pairs with supplied terms; never store or merge terms."""
        plan = self._policy("translation", "glossary_extractor")
        batch = select_passages(passages, only)
        targets = _targets(batch)
        if not batch:
            return []
        agent = GlossaryExtractor(self._client, self._config, language_policy=plan)
        return agent.extract(
            prompts.numbered([p.source for p in batch]),
            prompts.numbered(targets),
            list(term_snapshot(glossary_terms)),
        )

    @staticmethod
    def _precision_inputs(
        batch: tuple[Passage, ...],
        glossary_terms: GlossaryInput,
        context: str,
        style: str,
        book_synopsis: str,
        chapter_digest: str,
        annotation_contexts: list[list[dict[str, str]]] | None,
        next_source: str,
        allow_empty_translations: bool,
    ) -> PrecisionInputs:
        sources = [p.source for p in batch]
        return PrecisionInputs(
            sources=tuple(sources),
            terms=term_snapshot(glossary_terms),
            context=context,
            style=style,
            book_synopsis=book_synopsis,
            chapter_digest=chapter_digest,
            annotation_contexts=Translator._validate_annotation_contexts(
                sources, annotation_contexts
            ),
            next_source=next_source,
            allow_empty_translations=allow_empty_translations,
        )

    def _precision(self) -> PrecisionAgent:
        return PrecisionAgent(
            self._client, self._config, language_policy=self._policy("translation", "precision")
        )

    def precision_draft(
        self,
        passages: Sequence[Passage],
        *,
        glossary_terms: GlossaryInput = (),
        context: str = "",
        style: str = "",
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        next_source: str = "",
        allow_empty_translations: bool = False,
    ) -> tuple[Passage, ...]:
        """Generate one fresh draft for all supplied sources, ignoring their current targets."""
        batch = select_passages(passages)
        inputs = self._precision_inputs(
            batch,
            glossary_terms,
            context,
            style,
            book_synopsis,
            chapter_digest,
            annotation_contexts,
            next_source,
            allow_empty_translations,
        )
        targets = self._precision().translate(inputs)
        return tuple(replace(p, target=t) for p, t in zip(batch, targets, strict=True))

    def precision_synthesize(
        self,
        passages: Sequence[Passage],
        drafts: Sequence[Sequence[Passage]],
        *,
        glossary_terms: GlossaryInput = (),
        context: str = "",
        style: str = "",
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        next_source: str = "",
        allow_empty_translations: bool = False,
    ) -> tuple[Passage, ...]:
        """Synthesize exactly three drafts whose ordered IDs and sources match the supplied text."""
        batch = select_passages(passages)
        if len(drafts) != 3:
            raise PrecisionError("Precision synthesis requires three initial drafts")
        identity = [(p.id, p.source) for p in batch]
        candidates = []
        for draft in drafts:
            ordered_draft = select_passages(draft)
            if [(p.id, p.source) for p in ordered_draft] != identity:
                raise PrecisionError("Precision draft IDs and sources must match the input order")
            candidates.append(_targets(ordered_draft))
        inputs = self._precision_inputs(
            batch,
            glossary_terms,
            context,
            style,
            book_synopsis,
            chapter_digest,
            annotation_contexts,
            next_source,
            allow_empty_translations,
        )
        targets = self._precision().synthesize(inputs, candidates)
        return tuple(replace(p, target=t) for p, t in zip(batch, targets, strict=True))

    def scan_chunk(
        self,
        passages: Sequence[Passage],
        *,
        glossary_terms: GlossaryInput = (),
        object_contexts: list[list[dict[str, str]]] | None = None,
    ) -> ChunkScan:
        """Scan one aligned chunk for candidates; no verification, fixes or publication."""
        batch = select_passages(passages)
        sources = [p.source for p in batch]
        targets = _targets(batch)
        objects = Translator._validate_annotation_contexts(sources, object_contexts)
        agent = Reviewer(
            self._client, self._config, language_policy=self._policy("review", "reviewer")
        )
        result = agent.review_result(
            sources, targets, list(term_snapshot(glossary_terms)), object_contexts=objects
        )
        return ChunkScan(
            passages=batch,
            issues=tuple(
                ChunkIssue(
                    index=row["index"],
                    passage_id=batch[row["index"]].id,
                    type=row["type"],
                    detail=row["detail"],
                    suggestion=row["suggestion"],
                )
                for row in result.issues
            ),
            glossary_alerts=tuple(
                ChunkGlossaryAlert(
                    index=row["index"],
                    passage_id=batch[row["index"]].id,
                    term=row["term"],
                    stored_target=row["stored_target"],
                    note=row["note"],
                    detail=row["detail"],
                )
                for row in result.glossary_alerts
            ),
            repaired=result.repaired,
        )

    def align_annotations(self, units: Sequence[AlignmentUnit]) -> list[AlignmentResult]:
        """Locate annotations in immutable targets; results bind offsets to the target digest."""
        agent = AnnotationAligner(
            self._client,
            self._config,
            language_policy=self._policy("translation", "annotation_aligner"),
        )
        return agent.align_units(list(units))

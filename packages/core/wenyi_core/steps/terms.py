"""Glossaries and the model steps that build them, at whatever moment you choose."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from ..glossary.store import GlossaryStore, source_matches_text
from ..models.glossary import GlossaryTerm
from ..storage.protocol import Storage
from ..text.units import Unit, unit_list
from .agents.glossary_extractor import GlossaryExtractor, TranslatedSegmentEvidence
from .agents.glossary_note import GlossaryNoteAgent, NoteResult, NoteWindow
from .base import ModelStep, TermsLike, term_list

Term = GlossaryTerm
_LOGGER = logging.getLogger(__name__)

__all__ = [
    "Glossary",
    "NoteWindow",
    "Term",
    "TermExtractor",
    "TermNotes",
    "TranslatedSegmentEvidence",
]


class Glossary:
    """An ordered collection of terms, one per source spelling.

    ``add`` keeps an existing mapping and ``set`` replaces it, so the decision is always
    yours. Pass a glossary, a list of terms or a plain ``{source: target}`` dictionary to any
    step. ``Project.glossary`` is the same class, stored in the project file.
    """

    def __init__(self, terms: TermsLike = ()) -> None:
        self._terms: dict[str, Term] = {}
        for term in term_list(terms):
            self.add(term)

    def add(self, term: Term | str, target: str = "", **details: Any) -> bool:
        """Add a term unless its source is already known; return whether it was added."""
        new = _term(term, target, details)
        if new.source in self._terms:
            return False
        self._write(new)
        return True

    def set(self, term: Term | str, target: str = "", **details: Any) -> None:
        """Add a term or replace the one with the same source, keeping its position."""
        self._write(_term(term, target, details))

    def remove(self, source: str) -> None:
        self._terms.pop(source, None)

    def get(self, source: str) -> Term | None:
        return self._terms.get(source)

    def matching(self, texts: Iterable[Unit | str]) -> list[Term]:
        """Return the terms, by spelling or alias, that occur in these source texts."""
        text = "\n".join(
            str(item.text) if isinstance(item, Unit) else item for item in unit_list(texts)
        )
        return GlossaryStore.terms_in(list(self), text)

    def _write(self, term: Term) -> None:
        self._terms[term.source] = term

    def __iter__(self) -> Iterator[Term]:
        return iter(tuple(self._terms.values()))

    def __len__(self) -> int:
        return len(self._terms)

    def __contains__(self, source: object) -> bool:
        return source in self._terms


class TermExtractor(ModelStep):
    """Find names and fixed expressions in text that has already been translated."""

    _agent_types = (GlossaryExtractor,)
    _templates = ("glossary_extractor_system", "glossary_history_system")
    _contract = "terms_contract"
    _agents: tuple[GlossaryExtractor]

    def extract(
        self,
        units: Iterable[Unit],
        *,
        known: TermsLike = (),
        history: Sequence[Unit] = (),
    ) -> list[Term]:
        """Return candidate terms with the translations these units actually use.

        ``known`` terms are shown to the model for consistency. Pass earlier translated units
        as ``history`` to take a new term's translation from its first appearance instead,
        with one more request; a term whose earlier rendering is unclear is left out.
        Nothing is stored: add what you accept to your glossary.
        """
        pairs = _pairs(units)
        if not pairs:
            return []
        [agent] = self._agents
        existing = term_list(known)
        found = agent.extract(
            "\n".join(source for source, _ in pairs),
            "\n".join(target for _, target in pairs),
            existing,
        )
        spellings = {term.source for term in existing}
        new = [term for term in found if term.source not in spellings]
        first: dict[str, TranslatedSegmentEvidence] = {}
        for position, (source, target) in enumerate(_pairs(history)):
            for term in new:
                if term.source not in first and source_matches_text(term.source, source):
                    first[term.source] = TranslatedSegmentEvidence(0, position, source, target)
        try:
            return agent._align_with_first_occurrences(new, first)[0]
        except ValueError as error:
            _LOGGER.warning("Left out %d terms with an unclear first use: %s", len(first), error)
            return [term for term in new if term.source not in first]

    def extract_and_store(
        self,
        store: Storage | GlossaryStore,
        source_text: str,
        target_text: str,
        chapter: int,
        *,
        history: Iterable[TranslatedSegmentEvidence] = (),
        before: tuple[int, int] | None = None,
        source_corpus: str | None = None,
        admit: Callable[[Term, int | None], str] | None = None,
    ) -> dict[str, int]:
        """Extract into a workflow's own storage, recording conflicts instead of overwriting."""
        return self._agents[0].extract_and_store(
            store,
            source_text,
            target_text,
            chapter,
            history=history,
            before=before,
            source_corpus=source_corpus,
            **({"admit": admit} if admit is not None else {}),
        )


class TermNotes(ModelStep):
    """Maintain a cited note on one term, such as who uses a name and in which relationship."""

    _agent_types = (GlossaryNoteAgent,)
    _templates = ("glossary_note_system",)
    _agents: tuple[GlossaryNoteAgent]

    def update(self, term: Term, units: Iterable[Unit]) -> Term:
        """Return the term with facts supported by these translated units added to its note."""
        pairs = tuple(_pairs(units))
        hits = [
            index
            for index, (source, _) in enumerate(pairs)
            if source_matches_text(term.source, source)
        ]
        if not hits:
            return term
        lines = self.propose(term, NoteWindow(0, 0, pairs), hits).lines
        return replace(term, note="\n".join(filter(None, [term.note, *lines])))

    def propose(self, term: Term, window: NoteWindow, hits: list[int]) -> NoteResult:
        """Return accepted log lines and rejections without changing the term."""
        return self._agents[0].update(term, window, hits)

    @property
    def fingerprint(self) -> str:
        """Identify the prompt, for workflows that cache results."""
        return self._agents[0].language_policy.task_fingerprint("glossary_note_system")


def _term(term: Term | str, target: str, details: Mapping[str, Any]) -> Term:
    if isinstance(term, Term):
        if target or details:
            raise TypeError("Pass either a Term or its fields, not both")
        return term
    if not term.strip() or not target.strip():
        raise ValueError("A term needs a source and a target")
    return Term(term, target, **details)


def _pairs(units: Iterable[Unit]) -> list[tuple[str, str]]:
    return [(str(unit.text), str(unit.target)) for unit in units if unit.target is not None]

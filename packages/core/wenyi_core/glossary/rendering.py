"""Show glossary terms, and the notes that apply to a text, to a model."""

from __future__ import annotations

import json

from ..i18n.genres import DEFAULT_GENRE, Genre, compose
from ..i18n.resources import read_text
from ..models.glossary import GlossaryTerm
from .notes import guidance
from .store import GlossaryStore


def render_glossary(
    terms: list[GlossaryTerm],
    *,
    source_lang: str,
    note_source: str | None = None,
    genre: Genre = DEFAULT_GENRE,
) -> str:
    """Render mappings, optional source-scoped notes, and Japanese-source readings."""
    if not terms:
        return "(none)"
    lines = []
    for t in terms:
        extra = []
        if t.gender:
            extra.append(t.gender)
        if source_lang == "ja" and t.reading:
            extra.append(f"Pronunciation: {t.reading}")
        tag = f"({t.type}{(', ' + ', '.join(extra)) if extra else ''})"
        alias = f" [Aliases:  {', '.join(t.aliases)}]" if t.aliases else ""
        lines.append(f"- {t.source} → {t.target}{tag}{alias}")
    notes = render_term_notes(terms, note_source, genre=genre) if note_source is not None else ""
    if notes:
        lines.append(notes)
    return "\n".join(lines)


def render_term_notes(
    terms: list[GlossaryTerm], note_source: str, *, genre: Genre = DEFAULT_GENRE
) -> str:
    """Render notes for the terms found in ``note_source``, or ``""`` when none apply.

    Notes change with every batch while the mappings only grow at the end. A prompt that
    wants a cacheable prefix renders the two separately and puts the notes after the
    blocks that stay the same for the whole chapter.
    """
    relevant = {id(term) for term in GlossaryStore.terms_in(terms, note_source)}
    note_budget = 4096
    notes = []
    omitted = False
    for t in terms:
        if id(t) in relevant and (current := guidance(t.note, note_source)):
            note = json.dumps({"term": t.source, "note": current}, ensure_ascii=False)
            if len(note) <= note_budget:
                notes.append(note)
                note_budget -= len(note)
            else:
                omitted = True
    if not notes and not omitted:
        return ""
    lines = [compose(read_text("shared/glossary_notes.txt"), genre=genre).rstrip("\n"), *notes]
    if omitted:
        lines.append("[Some relevant notes omitted in full to respect the evidence budget.]")
    return "\n".join(lines)

"""Understand a whole work before translating it: style, chapter digests and a synopsis."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..i18n.languages import normalize_source_language
from ..i18n.prompts import render
from ..llm.connection import ModelLike, as_client
from .agents.analyzer import Analyzer
from .agents.synopsis import Synopsizer
from .base import ModelStep, TermsLike, term_list


class Analyst(ModelStep):
    """Read source text once and turn it into context that every later request can share."""

    _agent_types = (Analyzer, Synopsizer)
    _templates = ("analyzer_system", "chapter_digest_system", "book_synopsis_system")
    _agents: tuple[Analyzer, Synopsizer]

    def analyze(self, sample: str, chapter_digests: list[str] | None = None) -> dict[str, Any]:
        """Describe genre, tone, narration and the characters' voices from a source sample."""
        if chapter_digests is None:
            return self._agents[0].analyze(sample)
        return self._agents[0].analyze(sample, chapter_digests=chapter_digests)

    def style_brief(self, analysis: dict[str, Any], terms: TermsLike | None = None) -> str:
        """Condense an analysis into the ``style`` text translators and polishers accept."""
        if terms is None:
            return self._agents[0].style_brief(analysis)
        return self._agents[0].style_brief(analysis, terms=term_list(terms))

    def digest_chapter(self, text: str) -> str:
        """Summarize one chapter; long chapters are read in parts. Empty if any part fails."""
        return self._agents[1].digest_chapter(text)

    def book_synopsis(self, digests: Sequence[str], analysis_brief: str = "") -> str:
        """Merge chapter digests into one synopsis. Empty if any group of digests fails.

        Names stay in their original spelling, so the synopsis needs no glossary and no
        glossary change makes it stale.
        """
        return self._agents[1].book_synopsis(list(digests), analysis_brief)


def detect_language(model: ModelLike, sample: str) -> str:
    """Return the sample's language code, or an empty string if none was recognized.

    Languages without built-in guidance are returned as ISO 639 tags, such as ``th``.
    """
    data = as_client(model).complete_json(
        [
            {"role": "system", "content": render("language_detector_system")},
            {"role": "user", "content": sample[:1500]},
        ],
        operation="language.detect",
    )
    code = (data.get("language") if isinstance(data, dict) else "") or ""
    return normalize_source_language(str(code))

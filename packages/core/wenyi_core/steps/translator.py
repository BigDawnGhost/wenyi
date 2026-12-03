"""Translate ordered text while keeping exactly one result per paragraph."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from ..errors import WenyiError
from ..glossary import rendering
from ..i18n.genres import DEFAULT_GENRE
from ..llm.base import Messages
from ..llm.connection import ModelLike
from ..text.alignment.objects import marked_sources
from ..text.markers import Marked, elide_markers, mark
from ..text.richtext import RichText
from ..text.ruby import strip_ruby_markers
from ..text.tokens import count_tokens, render_recent_translations, split_sentences
from ..text.units import Unit, as_rich, unit_list
from .agents.title_translator import TitleOutputError, TitleTranslator
from .agents.translator import AlignmentError
from .agents.translator import Translator as TranslatorAgent
from .base import ModelStep, TermsLike, term_list
from .customization import Readings

__all__ = ["AlignmentError", "Draft", "TitleOutputError", "TranslationError", "Translator"]

_CARRIED_CONTEXT_TOKENS = 600
_SENTENCE_END = ".!?…\"'”’)"


class TranslationError(WenyiError, ValueError):
    """The model repeatedly returned no usable translation; nothing was saved for it."""

    code = "translation_failed"


@dataclass(frozen=True)
class Draft:
    """A text-level translation plus the conversation that produced it, if it was one request.

    ``indices`` are the positions the conversation translated; numbers and symbols are copied
    without asking the model.
    """

    targets: tuple[str, ...]
    conversation: Messages | None = None
    indices: tuple[int, ...] = ()


@dataclass(frozen=True)
class _Slice:
    """A request item: one unit, or one sentence-bounded part of an oversized unit."""

    unit: int
    source: str
    references: list[dict[str, str]]
    readings: bool

    @property
    def marked(self) -> str:
        return marked_sources([self.source], [self.references])[0]


class Translator(ModelStep):
    """Translate units in order, with exactly one result for each."""

    _agent_types = (TranslatorAgent, TitleTranslator)
    _templates = ("translator_system", "title_translator_system")
    _contract = "translation_contract"
    _agents: tuple[TranslatorAgent, TitleTranslator]
    _limit = 4000

    def __init__(
        self,
        model: ModelLike,
        source: str,
        target: str,
        *,
        instructions: str = "",
        system: str | None = None,
        genre: str = DEFAULT_GENRE,
        readings: str | Readings = "hint",
        max_request_tokens: int = 4000,
    ) -> None:
        if max_request_tokens <= 0:
            raise ValueError("max_request_tokens must be positive")
        super().__init__(
            model,
            source,
            target,
            instructions=instructions,
            system=system,
            genre=genre,
            readings=readings,
        )
        self._limit = max_request_tokens

    def translate(
        self,
        units: Iterable[Unit | RichText | str],
        *,
        glossary: TermsLike = (),
        context: str = "",
        following: str = "",
        style: str = "",
        synopsis: str = "",
        digest: str = "",
    ) -> list[RichText]:
        """Return one translation per unit, in order.

        ``context`` holds earlier translations, ``following`` the next source text, ``style``
        a style guide, ``synopsis`` and ``digest`` a summary of the whole work and of the
        current part. All are references the model must not translate. Placeholders travel with the text. Spans
        need a separate location step, so they are returned as ``unresolved``. Input over
        ``max_request_tokens`` is sent as several requests, in order.
        """
        sources = [
            as_rich(unit.text if isinstance(unit, Unit) else unit) for unit in unit_list(units)
        ]
        marked = [mark(source, f"u{index}") for index, source in enumerate(sources)]
        slices = [
            piece
            for index, item in enumerate(marked)
            for piece in _slices(index, item, sources[index].readings, self._limit)
        ]
        terms = term_list(glossary)
        translated: list[str] = []
        asked: set[int] = set()  # Units at least one part of which went to the model.
        for request in _requests(slices, self._limit):
            done = len(translated)
            upcoming = done + len(request)
            carried = render_recent_translations(
                map(elide_markers, reversed(translated)), _CARRIED_CONTEXT_TOKENS
            )
            try:
                draft = self.draft(
                    [piece.source for piece in request],
                    references=[piece.references for piece in request],
                    glossary=terms,
                    style=style,
                    context="\n".join(part for part in (context, carried) if part),
                    following=slices[upcoming].source if upcoming < len(slices) else following,
                    synopsis=synopsis,
                    digest=digest,
                    readings=[piece.readings for piece in request],
                )
            except AlignmentError as error:
                raise TranslationError(
                    f"The model returned no usable translation for units {request[0].unit}–"
                    f"{request[-1].unit} of this request: {error.__cause__ or error}"
                ) from error
            for position, piece in enumerate(request):
                if position in draft.indices:
                    asked.add(piece.unit)
                    translated.append(draft.targets[position])
                else:  # Numbers and symbols are copied, with the objects between them.
                    translated.append(piece.marked)
        parts: list[list[tuple[str, str]]] = [[] for _ in sources]
        for piece, text in zip(slices, translated, strict=True):
            parts[piece.unit].append((piece.source, text))
        return [
            marked[index].restore(_joined(parts[index]), source.spans)
            if index in asked
            else replace(source, unresolved=(), readings=False)
            for index, source in enumerate(sources)
        ]

    def draft(
        self,
        texts: Sequence[str],
        *,
        references: list[list[dict[str, str]]] | None = None,
        glossary: TermsLike = (),
        style: str = "",
        context: str = "",
        following: str = "",
        synopsis: str = "",
        digest: str = "",
        allow_empty: bool = False,
        readings: Sequence[bool] | None = None,
    ) -> Draft:
        """Translate plain paragraphs in one request, for workflows that manage their own state.

        ``references`` describe notes and objects per paragraph, in the form
        ``markup.contexts`` produces; object markers stay in the returned text. Raises
        ``AlignmentError`` when even paragraph-by-paragraph requests give no usable output.
        ``readings`` tells which texts mark pronunciation as 〘…〙; by default all of them may.
        """
        marks = [True] * len(texts) if readings is None else list(readings)
        shown, shown_references = self._shown_all(texts, references, marks)
        targets, conversation, indices = self._agents[0].draft_batch(
            shown,
            glossary_terms=term_list(glossary),
            style=style,
            context=context,
            book_synopsis=synopsis,
            chapter_digest=digest,
            annotation_contexts=shown_references,
            next_source=self._shown(following),
            allow_empty_translations=allow_empty,
        )
        translated = set(indices)
        return Draft(
            tuple(
                strip_ruby_markers(text) if marks[index] else text
                for index, text in enumerate(
                    target if position in translated else texts[position]
                    for position, target in enumerate(targets)
                )
            ),
            conversation,
            tuple(indices),
        )

    def translate_titles(self, titles: Sequence[str], *, glossary: TermsLike = ()) -> list[str]:
        """Translate chapter or contents titles together, without running text around them."""
        if not titles:
            return []
        agent = self._agents[1]
        terms = rendering.render_glossary(term_list(glossary), source_lang=agent.src)
        return agent.translate(list(titles), terms)


def _slices(index: int, item: Marked, readings: bool, limit: int) -> Iterator[_Slice]:
    plain = item.plain
    start = 0
    for part in [plain] if count_tokens(plain) <= limit else split_sentences(plain, limit):
        end = start + len(part)
        yield _Slice(index, part, item.references(start, end), readings)
        start = end


def _requests(slices: list[_Slice], limit: int) -> Iterator[list[_Slice]]:
    request: list[_Slice] = []
    used = 0
    for piece in slices:
        tokens = count_tokens(piece.source)
        if request and used + tokens > limit:
            yield request
            request, used = [], 0
        request.append(piece)
        used += tokens
    if request:
        yield request


def _joined(parts: list[tuple[str, str]]) -> tuple[str, ...]:
    """Put back the white space between two parts that the model left out."""
    targets = [text for _, text in parts]
    for index in range(len(targets) - 1):
        before, after = targets[index], targets[index + 1]
        if not before or not after or before[-1].isspace() or after[0].isspace():
            continue
        left, right = parts[index][0], parts[index + 1][0]
        gap = left[len(left.rstrip()) :] + right[: len(right) - len(right.lstrip())]
        spaced = not (_wide(before[-1]) or _wide(after[0]))
        if "\n" in gap:
            targets[index] = before + gap
        elif gap and spaced:
            targets[index] = before + " "
        elif not gap and spaced and _wide(left[-1:]) and before[-1] in _SENTENCE_END:
            targets[index] = before + " "  # A language without spaces became one with them.
    return tuple(targets)


def _wide(char: str) -> bool:
    return bool(char) and unicodedata.east_asian_width(char) in "WF"

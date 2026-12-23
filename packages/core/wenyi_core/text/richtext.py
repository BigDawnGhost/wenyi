"""Text with styled spans and immutable objects, independent of any document format.

Each placeholder occupies one ``OBJECT_CHAR`` in the text, in order. That keeps a span
around an object, next to it or inside it distinguishable, which zero-width offsets cannot.
A translation is another RichText whose items keep the key and data of their source item,
so one format-owned renderer serves both the source and the translation.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Any

_LOGGER = logging.getLogger(__name__)

OBJECT_CHAR = "\ufffc"  # OBJECT REPLACEMENT CHARACTER, reserved by Unicode for this purpose.


@dataclass(frozen=True)
class Placeholder:
    """An object the model must move but never rewrite, such as a variable or a formula.

    ``data`` belongs to the format. ``hint`` tells the model what the object stands for;
    without it, string data is shown instead. Set ``note`` for something attached to the
    words before it, like a footnote number, instead of being part of the sentence: the model
    reads its hint but not the object itself, and the Aligner places it afterwards.
    """

    data: Any = None
    hint: str = ""
    key: str = ""
    note: bool = False


@dataclass(frozen=True)
class Span:
    """A nonempty styled or linked range, in characters. ``data`` belongs to the format."""

    start: int
    end: int
    data: Any = None
    key: str = ""


@dataclass(frozen=True)
class TextRun:
    """A slice of literal text or one placeholder, with its spans from outermost to innermost.

    ``start:end`` indexes ``RichText.text``. A placeholder occupies one character there
    but has empty ``text`` here, even when its data is a string.
    """

    text: str
    start: int
    end: int
    spans: tuple[Span, ...] = ()
    placeholder: Placeholder | None = None


@dataclass(frozen=True)
class RichText:
    """Immutable text plus the items positioned in it.

    ``unresolved`` is only used by translations: it lists source items with no reliable
    position yet. Nothing decides on the caller's behalf what to do with them. ``readings``
    says that 〘…〙 in this text is pronunciation printed above a word, not punctuation.
    """

    text: str
    placeholders: tuple[Placeholder, ...] = ()
    spans: tuple[Span, ...] = ()
    unresolved: tuple[Placeholder | Span, ...] = ()
    readings: bool = False

    def __post_init__(self) -> None:
        expected = self.text.count(OBJECT_CHAR)
        if expected != len(self.placeholders):
            raise ValueError(
                f"The text contains {expected} object characters (U+FFFC) but "
                f"{len(self.placeholders)} placeholders; build it with RichTextBuilder or protect()"
            )
        # Widest first at one start, so nesting order is stable and renderers can recurse.
        spans = sorted(self.spans, key=lambda span: (span.start, -span.end))
        open_ends: list[int] = []
        for span in spans:
            if not 0 <= span.start < span.end <= len(self.text):
                raise ValueError(f"Span {span.start}:{span.end} is empty or outside the text")
            while open_ends and open_ends[-1] <= span.start:
                open_ends.pop()
            if open_ends and span.end > open_ends[-1]:
                raise ValueError(f"Span {span.start}:{span.end} crosses another span")
            open_ends.append(span.end)
        object.__setattr__(self, "placeholders", _with_keys(self.placeholders, "p"))
        object.__setattr__(self, "spans", _with_keys(spans, "s"))
        object.__setattr__(self, "unresolved", tuple(self.unresolved))
        keys = [item.key for item in (*self.placeholders, *self.spans, *self.unresolved)]
        if len(set(keys)) != len(keys):
            raise ValueError("Rich text item keys must be unique")

    def __str__(self) -> str:
        """Readable text: styles are dropped and string-valued objects appear literally."""
        return self.render()

    def replace_range(self, start: int, end: int, value: str) -> RichText:
        """Replace literal text at original character offsets, retaining item keys and data."""
        if not 0 <= start < end <= len(self.text):
            raise ValueError("Expected a nonempty range inside the text")
        if OBJECT_CHAR in self.text[start:end] or OBJECT_CHAR in value:
            raise ValueError("A text edit cannot insert or replace a placeholder")
        delta = len(value) - (end - start)
        spans = []
        for span in self.spans:
            if not delta or span.end <= start:
                spans.append(span)
            elif span.start >= end:
                spans.append(replace(span, start=span.start + delta, end=span.end + delta))
            elif span.start <= start and span.end >= end and span.end + delta > span.start:
                spans.append(replace(span, end=span.end + delta))
            else:
                raise ValueError("Replacement would erase or ambiguously move a span boundary")
        return replace(self, text=self.text[:start] + value + self.text[end:], spans=tuple(spans))

    @property
    def items(self) -> tuple[Placeholder | Span, ...]:
        """Every item positioned in this text, placeholders first."""
        return (*self.placeholders, *self.spans)

    def iter_runs(self) -> Iterator[TextRun]:
        """Yield consecutive runs in reading order, splitting at span boundaries and objects.

        Only positioned items participate. Call ``with_fallback()`` first to include
        unresolved placeholders at the end.
        """
        objects = iter(self.placeholders)
        spans = iter(self.spans)
        upcoming = next(spans, None)
        active: list[Span] = []
        start = 0
        while start < len(self.text):
            # Spans open widest first and never cross, so the innermost ends first.
            while active and active[-1].end == start:
                active.pop()
            while upcoming is not None and upcoming.start == start:
                active.append(upcoming)
                upcoming = next(spans, None)

            if self.text[start] == OBJECT_CHAR:
                yield TextRun("", start, start + 1, tuple(active), next(objects))
                start += 1
                continue

            end = active[-1].end if active else len(self.text)
            if upcoming is not None:
                end = min(end, upcoming.start)
            marker = self.text.find(OBJECT_CHAR, start, end)
            if marker != -1:
                end = marker
            yield TextRun(self.text[start:end], start, end, tuple(active))
            start = end

    def render(
        self,
        *,
        placeholder: Callable[[Any], str] | None = None,
        span: Callable[[str, Any], str] | None = None,
        text: Callable[[str], str] | None = None,
    ) -> str:
        """Write the text back in a format's own syntax.

        ``placeholder(data)`` renders an object, ``span(inner, data)`` wraps already rendered
        content, and ``text(run)`` escapes literal text. Unresolved items are not rendered; a
        missing variable or formula is logged, because it usually means ``with_fallback()``
        was forgotten.
        """
        lost = [i for i in self.unresolved if isinstance(i, Placeholder) and not i.note]
        if lost:
            _LOGGER.warning("Rendering %r without %d of its objects", self.text[:60], len(lost))
        show = placeholder or _literal
        escape = text or _unchanged
        objects = iter(self.placeholders)

        def run(start: int, end: int) -> str:
            pieces = re.split(f"({OBJECT_CHAR})", self.text[start:end])
            return "".join(
                show(next(objects).data) if piece == OBJECT_CHAR else escape(piece)
                for piece in pieces
                if piece
            )

        def nested(start: int, end: int, spans: list[Span]) -> str:
            out = []
            while spans and spans[0].start < end:
                current = spans.pop(0)
                out.append(run(start, current.start))
                inner = nested(current.start, current.end, spans)
                out.append(span(inner, current.data) if span else inner)
                start = current.end
            out.append(run(start, end))
            return "".join(out)

        return nested(0, len(self.text), list(self.spans))

    def with_fallback(self) -> RichText:
        """Give up on unresolved items the safe way: append objects, drop styles.

        A missing variable or formula changes the meaning; a missing italic does not.
        """
        lost = tuple(item for item in self.unresolved if isinstance(item, Placeholder))
        return replace(
            self,
            text=self.text + OBJECT_CHAR * len(lost),
            placeholders=(*self.placeholders, *lost),
            unresolved=(),
        )


class RichTextBuilder:
    """Assemble RichText in reading order, without counting character offsets."""

    def __init__(self) -> None:
        self._parts: list[str] = []
        self._length = 0
        self._placeholders: list[Placeholder] = []
        self._spans: list[Span | None] = []
        self._open: list[tuple[int, int, Any]] = []

    def text(self, value: str) -> RichTextBuilder:
        if OBJECT_CHAR in value:
            raise ValueError("Literal text contains U+FFFC; add that object with placeholder()")
        self._parts.append(value)
        self._length += len(value)
        return self

    def placeholder(self, data: Any, *, hint: str = "", note: bool = False) -> RichTextBuilder:
        self._placeholders.append(Placeholder(data, hint, note=note))
        self._parts.append(OBJECT_CHAR)
        self._length += 1
        return self

    def open(self, data: Any) -> RichTextBuilder:
        """Start a span; everything added before the matching close() is inside it."""
        self._open.append((len(self._spans), self._length, data))
        self._spans.append(None)  # Reserve the position, so the outer span stays first.
        return self

    def close(self) -> RichTextBuilder:
        """End the innermost open span. A span around nothing is dropped."""
        if not self._open:
            raise ValueError("close() has no matching open()")
        position, start, data = self._open.pop()
        if start < self._length:
            self._spans[position] = Span(start, self._length, data)
        return self

    def build(self) -> RichText:
        if self._open:
            raise ValueError(f"{len(self._open)} open() calls have no matching close()")
        return RichText(
            "".join(self._parts),
            tuple(self._placeholders),
            tuple(span for span in self._spans if span is not None),
        )


def protect(text: str, pattern: str | re.Pattern[str]) -> RichText:
    """Turn every match, such as ``r"\\{\\w+\\}"``, into a placeholder holding the matched text."""
    builder = RichTextBuilder()
    end = 0
    for match in re.finditer(pattern, text):
        if match.group():
            builder.text(text[end : match.start()]).placeholder(match.group())
            end = match.end()
    return builder.text(text[end:]).build()


def _with_keys(items: Any, prefix: str) -> tuple[Any, ...]:
    return tuple(
        item if item.key else replace(item, key=f"{prefix}{index}")
        for index, item in enumerate(items)
    )


def _literal(data: Any) -> str:
    return data if isinstance(data, str) else ""


def _unchanged(value: str) -> str:
    return value


def to_json(value: RichText) -> dict[str, Any]:
    """Serialize without derived state; item data must already be plain JSON."""
    result: dict[str, Any] = {"text": value.text}
    if value.placeholders:
        result["placeholders"] = [_item_json(item) for item in value.placeholders]
    if value.spans:
        result["spans"] = [_item_json(item) for item in value.spans]
    if value.unresolved:
        result["unresolved"] = [_item_json(item) for item in value.unresolved]
    if value.readings:
        result["readings"] = True
    return result


def from_json(value: dict[str, Any]) -> RichText:
    return RichText(
        value["text"],
        tuple(Placeholder(**item) for item in value.get("placeholders", ())),
        tuple(Span(**item) for item in value.get("spans", ())),
        tuple(
            Span(**item) if "start" in item else Placeholder(**item)
            for item in value.get("unresolved", ())
        ),
        value.get("readings", False),
    )


def _item_json(item: Placeholder | Span) -> dict[str, Any]:
    # dataclasses.asdict() would rebuild nested data; keep the caller's JSON untouched.
    if isinstance(item, Span):
        return {"start": item.start, "end": item.end, "data": item.data, "key": item.key}
    encoded = {"data": item.data, "hint": item.hint, "key": item.key}
    return {**encoded, "note": True} if item.note else encoded

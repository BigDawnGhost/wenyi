"""The one record a format exchanges with the engine."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Any, TypeVar

from .richtext import Placeholder, RichText, Span, protect

UnitT = TypeVar("UnitT")
ItemT = TypeVar("ItemT", Placeholder, Span)
_EXTRA = "extra"  # Key prefix of items a translation has but its source has not.
PROSE = ("body", "title")  # The roles that serve as context by default.


@dataclass(frozen=True, init=False)
class Unit:
    """One piece of text to translate, in reading order.

    The engine translates ``text`` and fills ``target``. It understands three optional
    hints: context crosses a ``group`` only between the chapters of a document, only prose
    ``role`` values serve as context, and a stable ``id`` (a string-table key, say) ties
    saved work to this entry. ``meta`` is private to the format: the engine stores it and
    hands it back, and never looks inside.
    """

    text: RichText
    meta: Any
    id: str
    group: str
    role: str
    target: RichText | None

    def __init__(
        self,
        text: RichText | str,
        meta: Any = None,
        *,
        id: str = "",
        group: str = "",
        role: str = "body",
        target: RichText | str | None = None,
    ) -> None:
        object.__setattr__(self, "text", as_rich(text))
        object.__setattr__(self, "meta", meta)
        object.__setattr__(self, "id", id)
        object.__setattr__(self, "group", group)
        object.__setattr__(self, "role", role)
        object.__setattr__(
            self, "target", None if target is None else as_translation(target, self.text)
        )

    @property
    def output(self) -> RichText:
        """The text to write back: the translation, or the source if there is none."""
        return self.text if self.target is None else self.target


def as_rich(value: RichText | str) -> RichText:
    return RichText(value) if isinstance(value, str) else value


def following_text(
    units: Iterable[Unit],
    group: str,
    *,
    roles: Collection[str] = PROSE,
    across_groups: bool,
) -> str:
    """Return the source text that comes next, from the units after a batch of ``group``.

    Only units with one of ``roles`` serve. Another group is read only ``across_groups``, and
    never from its title on: a part that opens with a heading begins something new, not the
    rest of a sentence. Objects appear as ``…``, so that the model does not copy them.
    """
    for unit in units:
        if unit.group != group and (not across_groups or unit.role == "title"):
            return ""
        if unit.role in roles:
            return unit.text.render(placeholder=lambda _: "…")
    return ""


def unit_list(units: Iterable[UnitT]) -> list[UnitT]:
    """Copy a sequence of units, refusing a single string, which would iterate by character."""
    if isinstance(units, (str, RichText, Unit)):
        raise TypeError(f"Pass a list of texts, not a single {type(units).__name__}")
    return list(units)


def chapter_texts(units: Iterable[Unit]) -> dict[str, str]:
    """Return the text each ``group`` is summarized from: its headings and prose.

    Units with the role ``title`` or ``body`` follow each other in order, one per line.
    Notes, image descriptions, captions and page headers are left out, and so is a group
    without prose, such as a page that holds only a heading.
    """
    texts: dict[str, list[str]] = {}
    prose: set[str] = set()
    for unit in unit_list(units):
        if unit.role in ("title", "body"):
            texts.setdefault(unit.group, []).append(str(unit.text))
            if unit.role == "body":
                prose.add(unit.group)
    return {group: "\n".join(lines) for group, lines in texts.items() if group in prose}


def as_translation(value: RichText | str, source: RichText) -> RichText:
    """Tie a translation to its source: every source item is either placed or unresolved.

    Items are recognized by key, or by their data when the translation was built on its own,
    for example with ``protect``. In a plain string, variables written out literally count.
    A span around the whole source is around the whole translation, whatever its wording.
    """
    if isinstance(value, str):
        value = _find_objects(value, source)
    elif not isinstance(value, RichText):
        raise TypeError(f"A translation must be str or RichText, not {type(value).__name__}")
    known = {item.key: item for item in source.items}

    def recognized(item: Placeholder | Span) -> bool:
        own = known.get(item.key)
        if own is None:
            return item.key.startswith(_EXTRA)
        return type(own) is type(item) and own.data == item.data

    if not all(map(recognized, (*value.items, *value.unresolved))):
        value = RichText(
            value.text,
            tuple(_match(value.placeholders, source.placeholders)),
            tuple(
                replace(own, start=span.start, end=span.end)
                for own, span in zip(_match(value.spans, source.spans), value.spans, strict=True)
            ),
        )
    placed = {item.key for item in value.items}
    inherited: tuple[Span, ...] = ()
    if value.text.strip():
        inherited = tuple(
            replace(span, start=0, end=len(value.text))
            for span in whole_spans(source)
            if span.key not in placed
        )
        placed.update(span.key for span in inherited)
    return replace(
        value,
        spans=(*inherited, *value.spans),
        unresolved=tuple(item for item in source.items if item.key not in placed),
    )


def whole_spans(text: RichText) -> tuple[Span, ...]:
    """Return the spans that leave nothing but white space outside."""
    return tuple(
        span
        for span in text.spans
        if text.text[span.start : span.end].strip()
        and not text.text[: span.start].strip()
        and not text.text[span.end :].strip()
    )


def _match(items: Sequence[ItemT], own: Sequence[ItemT]) -> Iterator[ItemT]:
    """Pair items with the source's by equal data, in order; keep additional ones as extras."""
    free = list(own)
    for index, item in enumerate(items):
        found = next((other for other in free if other.data == item.data), None)
        if found is None:
            yield replace(item, key=f"{_EXTRA}{index}")
        else:
            free.remove(found)
            yield found


def _find_objects(text: str, source: RichText) -> RichText:
    """Turn the source's variables, such as ``{name}``, back into objects in a plain string."""
    literals = {
        item.data
        for item in source.placeholders
        if isinstance(item.data, str) and item.data.strip() and not item.note
    }
    if not literals:
        return RichText(text)
    longest_first = sorted(literals, key=len, reverse=True)
    return protect(
        text,
        "|".join(
            # A variable without brackets, such as ``x``, must not match inside a word.
            (r"(?<!\w)" if re.match(r"\w", literal) else "")
            + re.escape(literal)
            + (r"(?!\w)" if re.search(r"\w$", literal) else "")
            for literal in longest_first
        ),
    )

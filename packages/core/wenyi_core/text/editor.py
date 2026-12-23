"""Content editing over a fixed sequence of Units. Only adapters know physical locations."""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Literal

import regex

from .richtext import OBJECT_CHAR, RichText
from .units import Unit, unit_list

Side = Literal["source", "target"]


@dataclass(frozen=True)
class Match:
    unit: Unit
    index: int
    side: Side
    start: int
    end: int
    _editor: Editor = field(repr=False)

    @property
    def _original(self) -> str:
        return self.unit.text.text if self.side == "source" else self.unit.output.text

    @property
    def text(self) -> str:
        return self._original[self.start : self.end]

    @property
    def before(self) -> str:
        return self._original[: self.start]

    @property
    def after(self) -> str:
        return self._original[self.end :]


@dataclass(frozen=True)
class TextChange:
    """Half-open offsets refer to the selected side of the original unit at index."""

    index: int
    side: Side
    start: int
    end: int
    expected: str | None
    value: str


def _normalized(text: str) -> tuple[str, dict[int, int]]:
    parts = []
    size = 0
    boundaries = {0: 0}
    for cluster in regex.finditer(r"\X", text):
        part = unicodedata.normalize("NFKC", cluster.group())
        parts.append(part)
        size += len(part)
        boundaries[size] = cluster.end()
    return "".join(parts), boundaries


@dataclass(frozen=True, eq=False, init=False)
class Editor:
    """Search and edit an ordered snapshot without consulting format metadata."""

    units: tuple[Unit, ...]

    def __init__(self, units: Iterable[Unit]):
        snapshot = tuple(unit_list(units))
        if any(not isinstance(u, Unit) for u in snapshot):
            raise TypeError("Pass an iterable of Unit objects")
        object.__setattr__(self, "units", snapshot)

    @cached_property
    def _positions(self) -> dict[int, int | None]:
        # Do not hash Unit.meta or scan the whole book for every update. A repeated
        # reference can only be selected by position, even if it has a nonempty ID.
        positions: dict[int, int | None] = {}
        for index, unit in enumerate(self.units):
            key = id(unit)
            positions[key] = None if key in positions else index
        return positions

    def _index(self, item: Unit | int) -> int:
        if isinstance(item, int):
            if not 0 <= item < len(self.units):
                raise IndexError("Unknown unit position")
            return item
        index = self._positions.get(id(item))
        if index is None:
            raise ValueError("Expected one unit from this editor, or its position")
        return index

    def context(self, unit: Unit | int, *, before: int = 1, after: int = 1) -> tuple[Unit, ...]:
        """Include the requested unit and its neighbors, even across groups."""
        if before < 0 or after < 0:
            raise ValueError("Negative context length")
        index = self._index(unit)
        return self.units[max(0, index - before) : index + 1 + after]

    def concordance(
        self, *, source: str = "", target: str = "", target_not: str = ""
    ) -> Iterator[Unit]:
        """Select literal co-occurrences, not inferred word alignments."""
        for unit in self.units:
            if source not in unit.text.text:
                continue
            if target or target_not:
                if unit.target is None or target not in unit.target.text:
                    continue
                if target_not and target_not in unit.target.text:
                    continue
            yield unit

    def search(
        self,
        query: str,
        *,
        side: Side = "source",
        pattern: bool = False,
        ignore_case: bool = False,
        normalize: bool = False,
    ) -> Iterator[Match]:
        """Yield original offsets, even for normalized searches. Never substitute a missing target."""
        if side not in ("source", "target") or not query:
            raise ValueError("Choose source or target and provide nonempty search text")
        if not pattern:
            query = regex.escape(unicodedata.normalize("NFKC", query) if normalize else query)
        try:
            matcher = regex.compile(
                query, regex.VERSION1 | (regex.IGNORECASE if ignore_case else 0)
            )
        except (regex.error, OverflowError, RecursionError) as exc:
            raise ValueError(f"Invalid search pattern: {exc}") from None
        for index, unit in enumerate(self.units):
            original = unit.text if side == "source" else unit.target
            if original is None:
                continue
            subject = original.text
            boundaries = None
            if normalize and not unicodedata.is_normalized("NFKC", subject):
                subject, boundaries = _normalized(subject)
            try:
                for hit in matcher.finditer(subject, timeout=0.25):
                    start, end = hit.span()
                    if start >= end:
                        raise ValueError("Search patterns must not match empty text")
                    if boundaries is not None:
                        if start not in boundaries or end not in boundaries:
                            continue
                        start, end = boundaries[start], boundaries[end]
                    yield Match(unit, index, side, start, end, self)
            except TimeoutError:
                raise ValueError("Search pattern timed out; simplify it") from None

    def edit(self) -> Edits:
        return Edits(self)


class Edits:
    """One simultaneous batch; apply returns new units, never mutates its editor."""

    def __init__(self, editor: Editor):
        self._editor = editor
        self._changes: list[TextChange] = []

    def replace(self, match: Match, value: str) -> None:
        if match._editor is not self._editor or self._editor.units[match.index] is not match.unit:
            raise ValueError("Match belongs to another editor")
        self._changes.append(
            TextChange(match.index, match.side, match.start, match.end, match.text, value)
        )

    def update(self, unit: Unit | int, *, target: str) -> None:
        """Assign a complete translation, including a first translation or an empty one."""
        index = self._editor._index(unit)
        original = self._editor.units[index].target
        before = original.text if original is not None else None
        self._changes.append(TextChange(index, "target", 0, len(before or ""), before, target))

    def preview(self) -> tuple[TextChange, ...]:
        self.apply()
        return tuple(self._changes)

    def apply(self) -> list[Unit]:
        units = list(self._editor.units)
        groups: dict[tuple[int, Side], list[TextChange]] = defaultdict(list)
        for change in self._changes:
            groups[change.index, change.side].append(change)
        for (index, side), changes in groups.items():
            unit = units[index]
            text = unit.text if side == "source" else unit.target
            if text is None or not text.text:
                if len(changes) != 1:
                    raise ValueError("Edits overlap at the same empty location")
                if OBJECT_CHAR in changes[0].value:
                    raise ValueError("Cannot introduce a placeholder")
                text = RichText(changes[0].value)
            else:
                # Work backwards so positions always refer to the unedited input.
                boundary = len(text.text)
                for change in sorted(changes, key=lambda c: c.start, reverse=True):
                    if change.end > boundary:
                        raise ValueError("Edits overlap in the same unit")
                    if change.expected != text.text[change.start : change.end]:
                        raise ValueError("Stale text range")
                    text = text.replace_range(change.start, change.end, change.value)
                    boundary = change.start
            units[index] = (
                replace(unit, text=text) if side == "source" else replace(unit, target=text)
            )
        return units

    def for_editor(self, editor: Editor) -> tuple[TextChange, ...]:
        """Validate that an adapter is compiling against this exact view."""
        if self._editor is not editor:
            raise ValueError("Changes belong to another editor or revision")
        return self.preview()

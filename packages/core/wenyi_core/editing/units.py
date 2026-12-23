"""Bind whole SDK units to the saved slices of one frozen book."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..formats.documents import is_character, item_offsets, paragraph_units, saved_translation
from ..formats.markup.placements import PlacementRecord
from ..models.document import SKIP_META_KEY, Chapter, Segment
from ..text.alignment.objects import OBJECT_PREFIX
from ..text.editor import Editor, Edits, Problems, TextChange
from ..text.richtext import OBJECT_CHAR, Placeholder, RichText
from ..text.units import Unit
from .mapping import divide
from .models import Placement, TargetEdit
from .snapshot import Book, segment_id


def _label(text: str) -> RichText:
    return RichText(text, tuple(Placeholder() for _ in range(text.count(OBJECT_CHAR))))


@dataclass(frozen=True)
class _Slice:
    """One saved segment of a paragraph, and its part of the unit's translation."""

    key: str
    segment: Segment
    text: str


@dataclass(frozen=True)
class SavedUnits:
    editor: Editor
    segments: dict[str, Unit]
    slices: dict[str, tuple[_Slice, ...]]

    @classmethod
    def from_book(cls, book: Book, previous: SavedUnits | None = None) -> SavedUnits:
        """Describe every paragraph, or take it from ``previous`` if no edit has touched it.

        Revisions share the segments an edit leaves alone. What else a unit shows, such as
        the chapter's title or the text of a note, is never edited in a revision of a book.
        """
        book.require_book()
        units = []
        segments = {}
        positions: dict[str, tuple[_Slice, ...]] = {}
        kept = previous.slices if previous is not None else {}

        def known(chapter: Chapter, slices: tuple[Segment, ...]) -> Unit | None:
            parts = kept.get(segment_id(chapter.index, slices[0].index), ())
            if len(parts) != len(slices) or any(p.segment is not s for p, s in zip(parts, slices)):
                return None
            assert previous is not None
            return previous.segments[parts[0].key]

        for unit, slices in paragraph_units(book.chapters.values(), book.contexts, known=known):
            if unit.id:
                parts = kept[unit.id]
            else:
                keys = tuple(segment_id(unit.meta["chapter"], s.index) for s in slices)
                target, texts = None, tuple(s.target or "" for s in slices)
                if all(s.target is not None for s in slices if s.source.strip()):
                    target, texts = saved_translation(slices, unit.text)
                parts = tuple(map(_Slice, keys, slices, texts))
                unit = replace(unit, id=keys[0], target=target)
            positions[unit.id] = parts
            units.append(unit)
            segments.update((part.key, unit) for part in parts)
        for key, entry in book.titles().items():
            role = "title" if key.startswith("chapter:") else "navigation"
            translated = entry.get("title_translated")
            units.append(
                Unit(
                    _label(entry.get("title") or ""),
                    id=key,
                    group="titles",
                    role=role,
                    target=None if translated is None else _label(translated),
                )
            )
        return cls(Editor(units), segments, positions)

    def compile(self, edits: Edits) -> list[TargetEdit]:
        groups: dict[int, list[TextChange]] = defaultdict(list)
        for change in edits.for_editor(self.editor):
            if change.side != "target":
                raise ValueError("Workspace source text is read-only")
            groups[change.index].append(change)
        edited = edits.apply()
        result: list[TargetEdit] = []
        problems = Problems()
        for index, changes in groups.items():
            unit = self.editor.units[index]
            target = edited[index].target
            assert target is not None
            with problems.at(index, unit):
                slices = self.slices.get(unit.id)
                if slices is not None:
                    result += _paragraph(unit.target, target, slices, changes)
                elif unit.target is None or unit.target.text != target.text:
                    if OBJECT_PREFIX in target.text:
                        raise ValueError("Object markers do not belong in a title")
                    result.append(TargetEdit(op="title.update", id=unit.id, target=target.text))
        problems.check()
        return result


def _paragraph(
    before: RichText | None,
    after: RichText,
    slices: tuple[_Slice, ...],
    changes: list[TextChange],
) -> Iterator[TargetEdit]:
    """Write whole slices, with the position of every item the edit kept or stated."""
    if any(SKIP_META_KEY in part.segment.meta for part in slices):
        raise ValueError("This paragraph is left out of the translation")
    written = [part for part in slices if part.segment.source.strip() or part.text]
    parts = [part.text for part in written]
    edits = [(change.start, change.end, change.value) for change in changes]
    whole = before is None or edits[0][:2] == (0, len(before.text))
    if whole and not all(text.strip() for text in parts):
        parts = [part.segment.source for part in written]
        edits = [(0, sum(map(len, parts)), after.text)]
    texts = {
        part.key: text
        for part, text in zip(written, divide(parts, edits))
        if before is None or text != part.text
    }
    record = PlacementRecord(slices[0].segment)
    markers = {item["id"]: item["marker"] for item in record.items if "marker" in item}
    objects = iter(after.placeholders)

    def stored(text: str) -> str:
        pieces = []
        for char in text:
            if char == OBJECT_CHAR and not is_character(item := next(objects)):
                char = markers.get(item.key, "") if record.keeps_markers else ""
            pieces.append(char)
        return "".join(pieces)

    placements = None
    known = {item["id"] for item in record.items}
    if known:
        points = {item.key for item in after.placeholders}
        placements = [
            Placement(id=key, start=start, end=end)
            for key, start, end in item_offsets(after)
            if key in known and (key in points or start < end)
        ]
        # Moving only an object changes no slice's text.
        if not texts and before is not None and item_offsets(before) != item_offsets(after):
            texts = {slices[0].key: slices[0].text}
    for part in slices:
        text = stored(texts.get(part.key, part.text))
        if part.key not in texts:
            continue
        edit = TargetEdit(op="segment.update", id=part.key, target=text)
        # One slice states the positions of the whole paragraph.
        yield edit if placements is None else edit.model_copy(update={"placements": placements})
        placements = None

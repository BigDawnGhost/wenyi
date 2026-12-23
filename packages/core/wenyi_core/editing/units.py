"""Bind whole SDK units to the saved slices of one frozen book."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..formats.documents import is_character, item_offsets, paragraph_units, saved_translation
from ..formats.markup.placements import PlacementRecord
from ..models.document import SKIP_META_KEY, Segment
from ..text.alignment.objects import OBJECT_PREFIX
from ..text.editor import Editor, Edits, Problems, TextChange
from ..text.richtext import OBJECT_CHAR, Placeholder, RichText
from ..text.units import Unit
from .mapping import split_changes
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

    @property
    def field(self) -> tuple[str | None, str]:
        return (None if SKIP_META_KEY in self.segment.meta else self.key), self.text


@dataclass(frozen=True)
class SavedUnits:
    editor: Editor
    segments: dict[str, Unit]
    slices: dict[str, tuple[_Slice, ...]]

    @classmethod
    def from_book(cls, book: Book) -> SavedUnits:
        book.require_book()
        units = []
        segments = {}
        positions = {}
        for unit, slices in paragraph_units(book.chapters.values(), book.contexts):
            keys = tuple(segment_id(unit.meta["chapter"], s.index) for s in slices)
            target, parts = None, tuple(s.target or "" for s in slices)
            if all(s.target is not None for s in slices):
                target, parts = saved_translation(slices, unit.text)
            positions[keys[0]] = tuple(map(_Slice, keys, slices, parts))
            row = replace(unit, id=keys[0], target=target)
            units.append(row)
            segments.update((key, row) for key in keys)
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
    fields = [part.field for part in slices]
    if before is None or not before.text:
        if len(fields) != 1 or fields[0][0] is None:
            raise ValueError("Cannot assign an ambiguous or protected translation")
        texts = {slices[0].key: after.text}
    else:
        texts = {key: value for key, _, value in split_changes(fields, changes)}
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

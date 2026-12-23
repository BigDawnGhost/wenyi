"""Bind whole SDK units to the saved slices of one frozen book."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..formats.documents import paragraph_units
from ..models.document import SKIP_META_KEY
from ..text.alignment.objects import OBJECT_PREFIX
from ..text.editor import Editor, Edits
from ..text.richtext import OBJECT_CHAR, Placeholder, RichText
from ..text.units import Unit
from .mapping import split_changes
from .models import TargetEdit
from .snapshot import Book, segment_id


def _target(value: str | None) -> RichText | None:
    if value is None:
        return None
    return RichText(value, tuple(Placeholder() for _ in range(value.count(OBJECT_CHAR))))


@dataclass(frozen=True)
class SavedUnits:
    editor: Editor
    segments: dict[str, Unit]
    slices: dict[str, tuple[tuple[str | None, str | None], ...]]

    @classmethod
    def from_book(cls, book: Book) -> SavedUnits:
        book.require_book()
        units = []
        segments = {}
        positions = {}
        for unit, slices in paragraph_units(book.chapters.values(), book.contexts):
            ci = unit.meta["chapter"]
            keys = tuple(segment_id(ci, s.index) for s in slices)
            positions[keys[0]] = tuple(
                (None if SKIP_META_KEY in s.meta else key, s.target) for key, s in zip(keys, slices)
            )
            text = None
            if all(s.target is not None for s in slices):
                text = "".join(s.target or "" for s in slices)
            row = replace(unit, id=keys[0], target=_target(text))
            units.append(row)
            segments.update((key, row) for key in keys)
        for key, entry in book.titles().items():
            role = "title" if key.startswith("chapter:") else "navigation"
            units.append(
                Unit(
                    entry.get("title") or "",
                    id=key,
                    group="titles",
                    role=role,
                    target=_target(entry.get("title_translated")),
                )
            )
        return cls(Editor(units), segments, positions)

    def compile(self, edits: Edits) -> Iterator[TargetEdit]:
        groups = defaultdict(list)
        for change in edits.for_editor(self.editor):
            if change.side != "target":
                raise ValueError("Workspace source text is read-only")
            groups[change.index].append(change)
        for index, changes in groups.items():
            unit = self.editor.units[index]
            slices = self.slices.get(unit.id)
            if slices is None:
                fields = ((unit.id, unit.target.text if unit.target is not None else ""),)
            else:
                fields = tuple((key, text or "") for key, text in slices)
            if unit.target is None or not unit.target.text:
                if len(fields) != 1 or fields[0][0] is None:
                    raise ValueError("Cannot assign an ambiguous or protected translation")
                yield _edit(unit.id, changes[0].value)
                continue
            for key, _, value in split_changes(fields, changes):
                yield _edit(key, value)


def _edit(key: str, value: str) -> TargetEdit:
    if OBJECT_PREFIX in value and not key.startswith("segment:"):
        raise ValueError("Object markers do not belong in a title")
    op = "segment.update" if key.startswith("segment:") else "title.update"
    return TargetEdit(op=op, id=key, target=value)

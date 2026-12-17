"""The source text after a batch, chosen the way a project of the same book chooses it.

A project reads the book as units and offers the next prose unit, crossing into the next
chapter unless that chapter opens with a title. The workflow keeps the book as chapters of
slices instead, so it describes every paragraph as ``read`` does, cuts that description at
the slices, and applies the same rule to the result. Notes, image descriptions and
paragraphs a customization leaves out never serve, and objects appear as ``…``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import Any

from wenyi_core import Unit
from wenyi_core.formats.documents import paragraph_units
from wenyi_core.models import Segment
from wenyi_core.storage import Storage
from wenyi_core.text.richtext import OBJECT_CHAR, RichText
from wenyi_core.text.units import following_text


class Lookahead:
    """Answer what follows any point of a book; the book is read on the first question.

    Translation changes no source text, so the answer stays valid for one run.
    """

    def __init__(self, store: Storage, registry: dict[str, Any] | None) -> None:
        self._store = store
        self._registry = registry
        self._chapters: dict[int, list[Unit]] | None = None

    def following(self, chapter: int, end: int) -> str:
        """Return the reference for a batch that ends before text segment ``end``."""
        return following_text(self._after(chapter, end), str(chapter), across_groups=True)

    def _after(self, chapter: int, end: int) -> Iterator[Unit]:
        chapters = self._load()
        yield from chapters.get(chapter, [])[end:]
        for index, units in chapters.items():
            if index > chapter:
                yield from units

    def _load(self) -> dict[int, list[Unit]]:
        if self._chapters is None:
            indices = sorted(
                row["index"]
                for row in self._store.load_manifest().get("chapters", [])
                if isinstance(row.get("index"), int)
            )
            loaded = [self._store.load_chapter(index) for index in indices]
            pieces: dict[int, Unit] = {}
            for unit, slices in paragraph_units(loaded, self._registry):
                for segment, piece in zip(slices, cut(unit, slices), strict=True):
                    pieces[id(segment)] = piece
            self._chapters = {
                chapter.index: [
                    replace(
                        pieces.get(id(segment)) or Unit(segment.source), group=str(chapter.index)
                    )
                    for segment in chapter.text_segments
                ]
                for chapter in loaded
            }
        return self._chapters


def cut(unit: Unit, slices: Sequence[Segment]) -> list[Unit]:
    """Divide a paragraph's unit where its slices meet.

    An object at a cut belongs to the slice before it, as it does when the slices are
    translated. Ranges such as links are dropped: a reference only needs the words.
    """
    if len(slices) == 1:
        return [unit]
    text = unit.text.text
    objects = iter(unit.text.placeholders)
    pieces = []
    cursor = 0
    for number, segment in enumerate(slices):
        start = cursor
        for character in segment.source:
            # An object inserted before this character, not one the source itself contains.
            while text[cursor] == OBJECT_CHAR != character:
                cursor += 1
            cursor += 1
        following = slices[number + 1].source[:1] if number + 1 < len(slices) else ""
        while cursor < len(text) and text[cursor] == OBJECT_CHAR != following:
            cursor += 1
        piece = text[start:cursor]
        placeholders = tuple(next(objects) for _ in range(piece.count(OBJECT_CHAR)))
        pieces.append(replace(unit, text=RichText(piece, placeholders)))
    return pieces

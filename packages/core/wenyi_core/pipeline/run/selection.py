"""Leave out what a customized workflow does not want translated.

Rejected paragraphs are written in their source text. They are marked in the chapter itself,
so every stage, every later run and every storage backend agrees without knowing about the
choice. A mark covers a whole paragraph, all of its slices, and never deletes a translation:
a paragraph that is wanted again shows the translation it had and continues where it stopped.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from wenyi_core import Unit
from wenyi_core.formats.documents import paragraph_units
from wenyi_core.models import Chapter, Segment
from wenyi_core.models.document import SKIP_META_KEY
from wenyi_core.storage import STATUS_DONE, STATUS_PENDING, Storage

Select = Callable[[Unit], bool]


def select_paragraphs(
    chapters: Iterable[Chapter], registry: dict[str, Any] | None, select: Select
) -> set[int]:
    """Mark every paragraph as wanted or not; return the chapters whose marks changed.

    ``select`` sees each paragraph whole, as ``read`` returns it, even when it is kept as
    slices, and its answer applies to all of them.
    """
    changed = set()
    for unit, slices in paragraph_units(chapters, registry):
        skip = not select(unit)
        for segment in slices:
            if _mark(segment, skip=skip):
                changed.add(unit.meta["chapter"])
    return changed


def wanted_units(chapters: Iterable[Chapter], registry: dict[str, Any] | None) -> list[Unit]:
    """Return the paragraphs a run translates, as ``read`` returns them, in reading order."""
    return [
        unit
        for unit, slices in paragraph_units(chapters, registry)
        if not any(SKIP_META_KEY in segment.meta for segment in slices)
    ]


def update_selection(store: Storage, select: Select) -> None:
    """Change the choice for a started book; saved translations stay saved."""
    rows = store.load_manifest()["chapters"]
    chapters = {row["index"]: store.load_chapter(row["index"]) for row in rows}
    changed = select_paragraphs(chapters.values(), store.load_annotation_contexts(), select)
    for row in rows:
        chapter = chapters[row["index"]]
        if chapter.index not in changed:
            continue
        store.save_chapter(chapter)
        pending = any(segment.target is None for segment in chapter.text_segments)
        if pending and row["status"] == STATUS_DONE:
            store.set_chapter_status(chapter.index, STATUS_PENDING)
    if changed:
        store.log_event("selection_changed", chapters=sorted(changed))


def _mark(segment: Segment, *, skip: bool) -> bool:
    if skip == (SKIP_META_KEY in segment.meta):
        return False
    if skip:
        segment.meta[SKIP_META_KEY] = True
    else:
        del segment.meta[SKIP_META_KEY]
    return True

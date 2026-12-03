"""Leave out what a customized workflow does not want translated.

Rejected paragraphs keep their source text. They are marked in the chapter itself, so every
stage, every later run and every storage backend agrees without knowing about the choice.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from wenyi_core import Unit
from wenyi_core.formats.documents import note_anchors, paragraph_unit
from wenyi_core.models import Chapter, Segment
from wenyi_core.models.document import SKIP_META_KEY
from wenyi_core.storage import STATUS_DONE, STATUS_PENDING, Storage

Select = Callable[[Unit], bool]


def select_paragraphs(
    chapters: Iterable[Chapter], registry: dict[str, Any] | None, select: Select
) -> set[int]:
    """Apply the choice to untranslated paragraphs; return the chapters that changed."""
    loaded = list(chapters)
    notes = note_anchors(loaded, registry)
    changed = set()
    for chapter in loaded:
        wanted = True
        for segment in chapter.segments:
            if not segment.source.strip():
                continue
            if not segment.cont:  # Slices of one long paragraph share its decision.
                wanted = select(paragraph_unit(chapter, segment, registry, notes))
            if _mark(segment, skip=not wanted):
                changed.add(chapter.index)
    return changed


def update_selection(store: Storage, select: Select) -> None:
    """Change the choice for a started book, keeping everything that is already translated."""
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
    if segment.target is not None or skip == (SKIP_META_KEY in segment.meta):
        return False
    if skip:
        segment.meta[SKIP_META_KEY] = True
    else:
        del segment.meta[SKIP_META_KEY]
    return True

"""Apply explicit edits to a private view, detaching only affected content."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from copy import deepcopy
from dataclasses import replace

from ..formats.markup.objects import object_anchors
from ..formats.markup.placements import PlacementRecord
from ..models.document import SKIP_META_KEY, Segment
from ..models.glossary import GlossaryTerm
from ..text.alignment.objects import resolve_objects
from .models import Decision, Edit, Placement, Resolution, TargetEdit, TermEdit
from .snapshot import Book, segment_id


def apply_edits(book: Book, operations: Sequence[Edit], *, terms_only: bool = False) -> None:
    targets: dict[str, TargetEdit] = {}
    for edit in operations:
        if isinstance(edit, TermEdit):
            _apply_term(book, edit)
        elif terms_only:
            continue
        elif isinstance(edit, Decision):
            if edit.evidence:
                locations = book.cells(book)
                if any(item not in locations for item in edit.evidence):
                    raise ValueError("Unknown decision evidence location")
            book.decisions[f"decision:{edit.topic}"] = edit.model_dump()
        elif isinstance(edit, Resolution):
            if (
                not book.review
                or book.review.get("review_id") != edit.review_id
                or not any(issue["issue_id"] == edit.issue_id for issue in book.review["issues"])
            ):
                raise ValueError("Unknown issue in this Review snapshot")
            book.decisions[f"review:{edit.review_id}:{edit.issue_id}"] = edit.model_dump()
        else:
            targets[edit.id] = edit
    if targets:
        _apply_targets(book, targets)


def _apply_term(book: Book, edit: TermEdit) -> None:
    previous = book.terms.get(edit.source)
    fields = edit.model_dump(exclude={"op", "source"}, exclude_unset=True)
    if edit.op == "glossary.add":
        if previous is not None:
            raise ValueError(f"Term already exists: {edit.source}")
        book.terms[edit.source] = GlossaryTerm(source=edit.source, **fields)
    elif previous is None:
        raise ValueError(f"Term does not exist: {edit.source}")
    elif edit.op == "glossary.delete":
        book.terms[edit.source] = None
    else:
        book.terms[edit.source] = replace(previous, **fields)


def _apply_targets(book: Book, pending: dict[str, TargetEdit]) -> None:
    book.require_book()
    if any(key.startswith(("chapter:", "toc:")) for key in pending):
        book.manifest = deepcopy(book.manifest)
        titles = book.titles()
        for key in pending.keys() & titles.keys():
            titles[key]["title_translated"] = pending.pop(key).target
    affected = {int(key.split(":")[1]) for key in pending if key.startswith("segment:")}
    for ci in affected & book.chapters.keys():
        # Replays pass here once per revision. Copy the paragraphs they change, nothing else.
        segments = list(book.chapters[ci].segments)
        for start, end in paragraph_bounds(segments):
            keys = [segment_id(ci, segment.index) for segment in segments[start:end]]
            if pending.keys().isdisjoint(keys):
                continue
            group = [_detached(segment) for segment in segments[start:end]]
            touched = False
            placements = None
            required = _placed_objects(group)
            for key, segment in zip(keys, group):
                if key not in pending:
                    continue
                if SKIP_META_KEY in segment.meta or not segment.source.strip():
                    raise ValueError(f"Cannot edit excluded segment: {key}")
                edit = pending.pop(key)
                if edit.placements is not None:
                    placements = (placements or []) + edit.placements
                if edit.target != segment.target:
                    segment.target = edit.target
                    touched = True
            if touched or placements is not None:
                try:
                    _place(group, required, placements)
                except ValueError as error:
                    raise ValueError(f"{error} ({keys[0]})") from None
                segments[start:end] = group
        book.chapters[ci] = book.chapters[ci].model_copy(update={"segments": segments})
    if pending:
        raise ValueError(f"Unknown edit location: {next(iter(pending))}")


def paragraph_bounds(segments: list[Segment]) -> Iterator[tuple[int, int]]:
    """Give the bounds of each paragraph: a segment and its continuations."""
    start = 0
    for index in range(1, len(segments) + 1):
        if index == len(segments) or not segments[index].cont:
            yield start, index
            start = index


def _detached(segment: Segment) -> Segment:
    """Copy what an edit writes: the target and the records in the metadata."""
    return segment.model_copy(update={"meta": deepcopy(segment.meta)})


def _resolve(group: list[Segment]):
    return resolve_objects(
        [s.target or "" for s in group],
        object_anchors(PlacementRecord(group[0]).items),
        "".join(s.source for s in group),
    )


def _placed_objects(group: list[Segment]) -> set[str]:
    """Objects an edit must keep: all of a first translation's, else those with a position."""
    objects = {anchor.id for anchor in object_anchors(PlacementRecord(group[0]).items)}
    if not objects or not any(s.target for s in group):
        return objects
    resolved = _resolve(group)
    placed = {row["id"] for row in resolved.placements}
    placed |= {row["id"] for row in PlacementRecord(group[0]).positions("".join(resolved.targets))}
    return objects & placed


def _place(group: list[Segment], required: set[str], placements: list[Placement] | None) -> None:
    """Store only positions the edit states. Never reuse stale offsets or invent new ones."""
    record = PlacementRecord(group[0])
    source = "".join(s.source for s in group)
    resolved = _resolve(group)
    target = "".join(resolved.targets)
    items = {item["id"]: item for item in record.items}
    found = {row["id"]: row for row in resolved.placements}
    carried = set(found)
    stated = set()
    for order, row in enumerate(placements or ()):
        point = items.get(row.id, {}).get("mode") == "point"
        if (
            row.id not in items
            or row.id in stated
            or not row.start <= row.end <= len(target)
            or point != (row.start == row.end)
        ):
            raise ValueError(f"Invalid position for {row.id}")
        stated.add(row.id)
        found[row.id] = {
            "id": row.id,
            "mode": items[row.id]["mode"],
            "target_start": row.start,
            "target_end": row.end,
            "target_order": order,
            "status": "aligned",
            "method": "edited",
        }
    if required - (carried if record.keeps_markers else found.keys()):
        raise ValueError(
            "Keep every image, formula or other object of the paragraph: write U+FFFC (\ufffc) "
            "once for each, in the order of the source"
        )
    for item in record.items:
        whole = (item.get("source_start"), item.get("source_end")) == (0, len(source))
        if item.get("mode") == "range" and whole and item["id"] not in found:
            found[item["id"]] = {
                "id": item["id"],
                "mode": "range",
                "status": "aligned",
                "method": "whole_segment",
                "target_start": 0,
                "target_end": len(target),
            }
    if not record.keeps_markers:
        for segment, text in zip(group, resolved.targets):
            if segment.target is not None:
                segment.target = text
    record.settle(source, target, found.values())

"""Apply explicit edits to a private view, detaching only affected content."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

from ..formats.markup.placements import PlacementRecord
from ..models.document import SKIP_META_KEY, Segment
from ..models.glossary import GlossaryTerm
from .models import Decision, Edit, Resolution, TermEdit
from .snapshot import Book, segment_id


def apply_edits(book: Book, operations: list[Edit], *, terms_only: bool = False) -> None:
    targets = {}
    for edit in operations:
        if isinstance(edit, TermEdit):
            _apply_term(book, edit)
        elif terms_only:
            continue
        elif isinstance(edit, Decision):
            if edit.evidence:
                locations = book.cells()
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
            targets[edit.id] = edit.target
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


def _apply_targets(book: Book, pending: dict[str, str]) -> None:
    book.require_book()
    if any(key.startswith(("chapter:", "toc:")) for key in pending):
        book.manifest = deepcopy(book.manifest)
        titles = book.titles()
        for key in pending.keys() & titles.keys():
            titles[key]["title_translated"] = pending.pop(key)
    affected = {int(key.split(":")[1]) for key in pending if key.startswith("segment:")}
    for ci in affected & book.chapters.keys():
        chapter = book.chapters[ci].model_copy(deep=True)
        book.chapters[ci] = chapter
        groups: list[list[Segment]] = []
        for segment in chapter.segments:
            if not segment.cont or not groups:
                groups.append([])
            groups[-1].append(segment)
        for group in groups:
            touched = False
            for segment in group:
                key = segment_id(ci, segment.index)
                if key not in pending:
                    continue
                if SKIP_META_KEY in segment.meta or not segment.source.strip():
                    raise ValueError(f"Cannot edit excluded segment: {key}")
                target = pending.pop(key)
                if target != segment.target:
                    segment.target = target
                    touched = True
            if touched:
                _place(group)
    if pending:
        raise ValueError(f"Unknown edit location: {next(iter(pending))}")


def _place(group: list[Segment]) -> None:
    """Manual edits must not reuse stale offsets or invent positions for protected objects."""
    first = group[0]
    source = "".join(s.source for s in group)
    target = "".join(s.target or "" for s in group)
    record = PlacementRecord(first)
    found = []
    for item in record.items:
        if item.get("relation") == "inline_object":
            if target.count(item["marker"]) != 1:
                raise ValueError("Keep every protected object marker exactly once")
        elif item.get("mode") == "range" and (item.get("source_start"), item.get("source_end")) == (
            0,
            len(source),
        ):
            found.append(
                {
                    "id": item["id"],
                    "mode": "range",
                    "status": "aligned",
                    "method": "whole_segment",
                    "target_start": 0,
                    "target_end": len(target),
                }
            )
    record.settle(source, target, found)

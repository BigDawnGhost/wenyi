"""Read-only projections of saved locations and relationships, not editorial judgments."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy

from ..formats.markup.placements import PlacementRecord
from ..models.contexts import annotation_metadata
from ..models.document import Segment
from .snapshot import Book, segment_id


def segment_info(ci: int, segment: Segment) -> dict:
    return {
        "id": segment_id(ci, segment.index),
        "chapter": ci,
        "segment": segment.index,
        "source": segment.source,
        "target": segment.target,
        "kind": segment.kind,
        "anchor": segment.anchor,
        "path": segment.resource_href,
        "continuation": segment.cont,
    }


def title_groups(book: Book) -> list[dict]:
    """Join exact destinations only. Keep records without a destination independent."""
    groups: list[dict] = []
    destinations: dict[str, int] = {}
    entries: dict[str, int] = {}
    anchors: dict[str, set[int]] = defaultdict(set)

    def group_for(destination: str | None) -> int:
        if destination and destination in destinations:
            return destinations[destination]
        index = len(groups)
        groups.append(
            {"destination": destination, "navigation": [], "chapters": [], "linked_segments": []}
        )
        if destination:
            destinations[destination] = index
        return index

    for entry in book.manifest.get("meta", {}).get("toc_entries", []):
        if not entry.get("entry_id"):
            continue
        destination = None if entry.get("external") else entry.get("target_key") or None
        index = group_for(destination)
        entries[entry["entry_id"]] = index
        anchor = entry.get("segment_anchor")
        if anchor:
            anchors[anchor].add(index)
        groups[index]["navigation"].append(
            {
                "id": f"toc:{entry['entry_id']}",
                "kind": entry.get("kind"),
                "source": entry.get("title"),
                "target": entry.get("title_translated"),
                "path": entry.get("toc_path"),
                "href": entry.get("raw_href"),
                "external": entry.get("external", False),
                "depth": entry.get("depth"),
                "parent_index": entry.get("parent_index"),
                "node_index": entry.get("node_index"),
                "anchor": anchor,
            }
        )
    for row in book.manifest.get("chapters", []):
        entry_id = row.get("toc_entry_id")
        index = entries.get(entry_id)
        if index is None:
            # Sharing a resource does not establish which chapter a label describes.
            index = group_for(None)
        groups[index]["chapters"].append(
            {
                "id": f"chapter:{row['index']}",
                "chapter": row["index"],
                "toc_id": f"toc:{entry_id}" if entry_id else None,
                "source": row.get("title", ""),
                "target": row.get("title_translated"),
                "path": row.get("href"),
            }
        )
    for ci, segment in book.segments():
        landed = anchors.get(segment.anchor or "", set())
        linked = {
            destinations[item["target_key"]]
            for item in (annotation_metadata(segment) or {}).get("items", [])
            if item.get("relation") == "internal_link" and item.get("target_key") in destinations
        }
        for index in landed | linked:
            relations = []
            if index in landed:
                relations.append("destination")
            if index in linked:
                relations.append("internal_link")
            groups[index]["linked_segments"].append(
                {**segment_info(ci, segment), "relations": relations}
            )
    return groups


def differences(before: Book, after: Book) -> list[dict]:
    # Editorial decisions travel with a workspace, never through official publication.
    old = before.cells(after) | before.decisions
    new = after.cells(before) | after.decisions
    return [
        describe(key, old.get(key), new.get(key))
        for key in dict.fromkeys([*old, *new])
        if old.get(key) != new.get(key)
    ]


def position_warnings(before: Book, after: Book) -> list[dict]:
    """Name the notes, links and styles whose position in a paragraph an edit left unknown.

    Notes and links then move to the paragraph's end and styles are estimated or dropped.
    """
    warnings = []
    for ci, chapter in after.chapters.items():
        previous = before.chapters[ci]
        if chapter is previous:
            continue
        for old, segment in zip(previous.segments, chapter.segments):
            if segment is old or segment == old:
                continue
            known = PlacementRecord(old).statuses()
            record = PlacementRecord(segment)
            statuses = record.statuses()
            lost = [
                item.get("marker_text") or item.get("source_text") or item["id"]
                for item in record.items
                if statuses.get(item["id"], "aligned") != "aligned"
                and (old.target is None or known.get(item["id"]) == "aligned")
            ]
            if lost:
                warnings.append(
                    {
                        "id": segment_id(ci, segment.index),
                        "reason": "position_not_preserved",
                        "items": lost,
                    }
                )
    return warnings


def describe(key: str, before, after) -> dict:
    kind, _, name = key.partition(":")
    if kind == "segment":
        before = before.get("target") if before else None
        after = after.get("target") if after else None
    result = {"id": key, "before": deepcopy(before), "after": deepcopy(after)}
    if kind == "term":
        result["source"] = name
    return result

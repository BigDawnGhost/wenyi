"""One write-back of alignment results, shared by write() and the built-in workflow."""

from __future__ import annotations

from wenyi_core.formats.markup.placements import PlacementRecord
from wenyi_core.models.document import Segment
from wenyi_core.text.alignment import target_digest

SOURCE = "He was very tired."
TARGET = "他非常累。"


def aligned(item_id: str, start: int, end: int) -> dict:
    return {
        "id": item_id,
        "mode": "range" if start != end else "point",
        "target_start": start,
        "target_end": end,
        "status": "aligned",
        "method": "llm_markers",
    }


def test_missed_notes_move_to_the_paragraph_end_and_missed_objects_wait():
    items = [
        {"id": "img", "mode": "point", "relation": "inline_object", "source_start": 6},
        {"id": "link", "mode": "range", "relation": "link", "source_start": 7, "source_end": 11},
        {"id": "note", "mode": "point", "relation": "noteref", "source_start": 18},
    ]
    segment = Segment(index=0, source=SOURCE, meta={"epub_annotations": {"items": items}})
    record = PlacementRecord(segment)

    rows = record.settle(SOURCE, TARGET, [aligned("link", 1, 3), aligned("stray", 0, 0)])

    stored = segment.meta["epub_annotations"]
    assert stored["target_digest"] == target_digest(TARGET)
    assert [row["id"] for row in stored["placements"]] == ["img", "link", "note"]
    by_id = {row["id"]: row for row in rows}
    assert by_id["img"]["status"] == "pending" and by_id["img"]["target_start"] is None
    assert by_id["link"]["target_start"] == 1 and by_id["link"]["status"] == "aligned"
    assert by_id["note"] == {
        "id": "note",
        "mode": "point",
        "target_start": len(TARGET),
        "target_end": len(TARGET),
        "status": "fallback",
        "method": "paragraph_end",
    }


def test_docx_styles_keep_found_ranges_and_map_missed_ones_proportionally():
    items = [
        {"id": "s0", "mode": "range", "source_start": 7, "source_end": 11, "bold": True},
        {"id": "s1", "mode": "range", "source_start": 0, "source_end": 2, "italic": True},
        {"id": "s2", "mode": "range", "source_start": 3, "source_end": 6, "size_pt": 14},
    ]
    segment = Segment(index=0, source=SOURCE, meta={"docx_styles": {"items": items}})
    record = PlacementRecord(segment)
    # A size alone is not worth a request; the writer applies it from the source items.
    assert [item["id"] for item in record.items] == ["s0", "s1"]

    rows = record.settle(SOURCE, TARGET, [aligned("s0", 1, 3)])

    assert segment.meta["docx_styles"]["placements"] == rows
    assert rows[0] == {**aligned("s0", 1, 3), "bold": True}
    assert rows[1]["status"] == "fallback"
    assert rows[1]["method"] == "proportional_source_range"
    assert (rows[1]["target_start"], rows[1]["target_end"], rows[1]["italic"]) == (0, 1, True)


def test_items_outside_only_keep_their_earlier_rows_as_the_same_objects():
    items = [
        {"id": "a", "mode": "point", "relation": "noteref", "source_start": 2},
        {"id": "b", "mode": "point", "relation": "noteref", "source_start": 18},
    ]
    segment = Segment(index=0, source=SOURCE, meta={"annotations": {"items": items}})
    earlier = aligned("a", 1, 1)

    rows = PlacementRecord(segment).settle(SOURCE, TARGET, (), only={"b"}, kept={"a": earlier})

    stored = segment.meta["annotations"]["placements"]
    assert [row["id"] for row in rows] == ["b"]
    assert stored[0] is earlier and stored[1] is rows[0]


def test_a_paragraph_without_positioned_items_records_nothing():
    segment = Segment(index=0, source=SOURCE, meta={"docx_style": {"bold": True}})
    record = PlacementRecord(segment)

    assert record.items == []
    assert record.settle(SOURCE, TARGET, [aligned("x", 0, 1)]) == []
    assert segment.meta == {"docx_style": {"bold": True}}

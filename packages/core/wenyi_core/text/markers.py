"""Carry placeholders through a model request as markers the program can verify."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from .alignment.objects import ObjectAnchor, marked_sources, object_marker, resolve_objects
from .richtext import OBJECT_CHAR, Placeholder, RichText, Span


@dataclass(frozen=True)
class Marked:
    """One rich text prepared for a request: plain text plus where each object belongs."""

    plain: str
    anchors: tuple[ObjectAnchor, ...]
    items: tuple[Placeholder, ...]
    notes: tuple[tuple[ObjectAnchor, Placeholder], ...] = ()

    @property
    def text(self) -> str:
        """The text with markers, for prompts that show a passage as it is."""
        return marked_sources([self.plain], [self.references()])[0]

    def references(self, start: int = 0, end: int | None = None) -> list[dict[str, str]]:
        """Describe the objects in one slice; a boundary object belongs to the slice before."""
        last = len(self.plain) if end is None else end

        def inside(anchor: ObjectAnchor) -> bool:
            return start < anchor.source_offset <= last or start == anchor.source_offset == 0

        return [
            {"target_key": anchor.id, "source": item.hint}
            for anchor, item in self.notes
            if item.hint and inside(anchor)
        ] + [
            {
                "target_key": anchor.id,
                "source": describe(item),
                "marker": anchor.marker,
                "source_offset": str(anchor.source_offset - start),
            }
            for anchor, item in zip(self.anchors, self.items, strict=True)
            if inside(anchor)
        ]

    def restore(self, parts: Sequence[str], spans: Iterable[Span]) -> RichText:
        """Turn validated markers back into objects; report every other item as unresolved."""
        # The model has no reason to emit U+FFFC; only a validated marker becomes an object.
        cleaned = tuple(part.replace(OBJECT_CHAR, "") for part in parts)
        resolved = resolve_objects(cleaned, self.anchors, self.plain)
        items = {anchor.id: item for anchor, item in zip(self.anchors, self.items, strict=True)}
        placed = sorted(
            resolved.placements, key=lambda row: (row["target_start"], row["target_order"])
        )
        text = "".join(resolved.targets)
        pieces = []
        cursor = 0
        for row in placed:
            pieces += [text[cursor : row["target_start"]], OBJECT_CHAR]
            cursor = row["target_start"]
        found = {row["id"] for row in placed}
        return RichText(
            "".join((*pieces, text[cursor:])),
            tuple(items[row["id"]] for row in placed),
            unresolved=(
                *(item for key, item in items.items() if key not in found),
                *(item for _, item in self.notes),
                *spans,
            ),
        )

    def readable(self, text: str) -> str:
        """Replace markers in model prose, such as a suggestion, with what they stand for."""
        for anchor, item in zip(self.anchors, self.items, strict=True):
            text = text.replace(anchor.marker, item.data if isinstance(item.data, str) else "…")
        return text


def mark(value: RichText, prefix: str) -> Marked:
    """Give each object a marker unique in the request, at its offset in the plain text."""
    plain = value.text.replace(OBJECT_CHAR, "")
    anchors = []
    offset = 0
    for number, run in enumerate(value.text.split(OBJECT_CHAR)[:-1]):
        offset += len(run)
        identity = f"{prefix}.{number}"
        anchors.append(ObjectAnchor(identity, object_marker(identity, plain), offset))
    pairs = list(zip(anchors, value.placeholders, strict=True))
    return Marked(
        plain,
        tuple(anchor for anchor, item in pairs if not item.note),
        tuple(item for _, item in pairs if not item.note),
        tuple((anchor, item) for anchor, item in pairs if item.note),
    )


def mark_pair(source: RichText, target: RichText, prefix: str) -> tuple[Marked, Marked]:
    """Mark a source and its translation so the same object carries the same marker."""
    marked = mark(source, prefix)
    by_key = {item.key: anchor for item, anchor in zip(marked.items, marked.anchors, strict=True)}
    own = mark(target, f"{prefix}t")
    anchors = tuple(
        ObjectAnchor(known.id, known.marker, anchor.source_offset)
        if (known := by_key.get(item.key)) and known.marker not in own.plain
        else anchor
        for item, anchor in zip(own.items, own.anchors, strict=True)
    )
    return marked, Marked(own.plain, anchors, own.items, own.notes)


def mark_revision(source: Marked, target: Marked) -> Marked:
    """Accept the markers of both sides, so a revision loses no object either of them had."""
    known = {anchor.id for anchor in source.anchors}
    extra = [
        (replace(anchor, source_offset=0), item)
        for anchor, item in zip(target.anchors, target.items, strict=True)
        if anchor.id not in known
    ]
    return Marked(
        source.plain,
        (*source.anchors, *(anchor for anchor, _ in extra)),
        (*source.items, *(item for _, item in extra)),
        source.notes,
    )


def elide_markers(text: str) -> str:
    """Show objects as ``…`` in context: a marker there invites the model to copy it."""
    return re.sub(r"〘object:[^〙]+〙", "…", text)


def describe(item: Placeholder) -> str:
    if item.hint:
        return item.hint
    if isinstance(item.data, str) and item.data.strip():
        return item.data
    return "Original immutable object"

"""Record where a paragraph's positioned items landed in its translation.

DOCX keeps mixed character styles in ``docx_styles``; markup formats keep notes, links and
protected objects in their annotation metadata. ``write()`` and the built-in workflow both
store placements through :class:`PlacementRecord`, so an item alignment missed falls back
by the same rules whichever caller found the other positions.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import Any

from ...models.contexts import annotation_metadata
from ...models.document import Segment
from ...text.alignment import AlignmentResult, target_digest
from .docx_styles import merge_align_results, needs_alignment
from .objects import annotation_placements


class PlacementRecord:
    """The items one paragraph asks to have placed, and the record their positions go to."""

    def __init__(self, segment: Segment) -> None:
        styles = segment.meta.get("docx_styles")
        self._styles = isinstance(styles, dict)
        self._record = styles if isinstance(styles, dict) else annotation_metadata(segment)
        raw = self._record.get("items") if self._record is not None else None
        items = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        # Only bold, italic, underline and color spans are worth a request; size alone is not.
        self.items: list[dict[str, Any]] = (
            [item for item in items if needs_alignment(item)] if self._styles else items
        )

    def settle(
        self,
        source: str,
        target: str,
        found: Iterable[Mapping[str, Any]] = (),
        *,
        only: Collection[str] | None = None,
        kept: Mapping[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Store each item's position in ``target`` and return the rows settled now.

        ``found`` holds the positions alignment returned. An item without a usable one falls
        back: a note or link moves to the paragraph end, a protected object stays pending
        without offsets, and a style range is mapped proportionally from ``source``.
        ``only`` limits the items settled now; ``kept`` supplies the rows of the others.
        The stored rows are the returned and kept objects themselves, in item order.
        """
        if self._record is None:
            return []
        chosen = self.items if only is None else [i for i in self.items if i["id"] in only]
        if self._styles:
            rows, _ = merge_align_results(source, target, chosen, list(found))
        else:
            result = AlignmentResult("", target_digest(target), tuple(found))
            rows = annotation_placements(result, tuple(chosen), target)
        placed = dict(kept or {})
        placed.update({row["id"]: row for row in rows})
        self._record["target_digest"] = target_digest(target)
        self._record["placements"] = [
            placed[key] for item in self.items if (key := str(item.get("id"))) in placed
        ]
        return rows

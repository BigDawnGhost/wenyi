"""Find where styled spans and lost objects belong in a finished translation."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

from ..llm.connection import ModelLike
from ..text.alignment import AlignmentResult, AlignmentUnit
from ..text.alignment.object_repair import repair_object_markers
from ..text.alignment.objects import object_marker
from ..text.markers import describe
from ..text.richtext import OBJECT_CHAR, Placeholder, RichText, Span
from ..text.units import Unit, as_rich, as_translation, unit_list, whole_spans
from .agents.annotation_aligner import AnnotationAligner
from .base import ModelStep

_LOGGER = logging.getLogger(__name__)


class Aligner(ModelStep):
    """Resolve the ``unresolved`` items of translations without changing their wording.

    Text the translation kept, such as a citation, is found without a request, and so is a
    span around the whole text or around objects alone. Other items cost one small request
    each; a long span can take a second one, because the words outside it are located first.
    An item without a reliable place stays unresolved: use ``RichText.with_fallback()`` or
    your own policy when writing.
    """

    _agent_types = (AnnotationAligner,)
    _templates = ()
    _agents: tuple[AnnotationAligner]
    _workers = 4

    def __init__(self, model: ModelLike, source: str, target: str, *, max_workers: int = 4) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be at least 1")
        super().__init__(model, source, target)
        self._workers = max_workers
        # Requests are spread over units here, so one unit must not open its own pool too.
        self._config.pipeline.annotation_alignment_concurrency = 1

    def align_unit(self, unit: AlignmentUnit) -> AlignmentResult:
        """Locate points and ranges in plain text, for formats that keep their own offsets."""
        return self._agents[0].align_unit(unit)

    def align(
        self,
        sources: Iterable[Unit | RichText | str],
        targets: Iterable[RichText | str],
    ) -> list[RichText]:
        """Return the translations in order, with as many items positioned as possible."""
        pairs = []
        for unit, target in zip(unit_list(sources), targets, strict=True):
            source = as_rich(unit.text if isinstance(unit, Unit) else unit)
            pairs.append((source, as_translation(target, source)))
        if not any(target.unresolved for _, target in pairs):
            return [target for _, target in pairs]
        with (
            self._llm.interrupt_scope(),
            ThreadPoolExecutor(min(self._workers, len(pairs))) as pool,
        ):
            results = list(pool.map(lambda pair: self._align_one(*pair), pairs))
        if lost := sum(len(result.unresolved) for result in results):
            _LOGGER.warning(
                "%d rich text items have no reliable position and stay unresolved", lost
            )
        return results

    def _align_one(self, source: RichText, target: RichText) -> RichText:
        # Objects first: a span may need to surround them.
        for item in target.unresolved:
            if isinstance(item, Placeholder):
                target = self._place_object(source, target, item)
        for item in target.unresolved:
            if isinstance(item, Span):
                target = self._place_span(source, target, item)
        return target

    def _place_object(self, source: RichText, target: RichText, item: Placeholder) -> RichText:
        index = next((i for i, own in enumerate(source.placeholders) if own.key == item.key), None)
        if index is None or not target.text.replace(OBJECT_CHAR, "").strip():
            return target
        offset = _plain_offset(source.text, _object_position(source.text, index))
        request: dict[str, Any] = {
            "id": "object",
            "mode": "point",
            "source_start": offset,
            "source_end": offset,
        }
        if not item.note:  # An object inside the sentence, not a mark following its referent.
            request["object_reference"] = {"kind": "object", "source": describe(item)}
            request["validation_errors"] = [{"code": "unresolved_placement", "id": "object"}]
        result = repair_object_markers(
            AlignmentUnit(
                "object",
                source.text.replace(OBJECT_CHAR, ""),
                target.text.replace(OBJECT_CHAR, ""),
                (request,),
            ),
            self._agents[0],
        )
        [row] = result.placements
        if row["status"] != "aligned":
            return target
        return _insert_object(source, target, item, row["target_start"])

    def _place_span(self, source: RichText, target: RichText, item: Span) -> RichText:
        if item not in source.spans or not target.text.strip():
            return target
        position = _around_objects(source, target, item) or self._locate(source, target, item)
        if position is None:
            return target
        start, end = position
        remaining = tuple(other for other in target.unresolved if other.key != item.key)
        try:
            return replace(
                target,
                spans=(*target.spans, replace(item, start=start, end=end)),
                unresolved=remaining,
            )
        except ValueError:
            # Independently located spans can cross; keep the earlier, outer one.
            return target

    def _locate(self, source: RichText, target: RichText, item: Span) -> tuple[int, int] | None:
        """Ask for the translated counterpart, showing objects as the same readable tokens."""
        tokens = _tokens(source, target)
        marked_source, source_map = _marked(source, tokens)
        marked_target, target_map = _marked(target, tokens)
        result = self._agents[0].align_unit(
            AlignmentUnit(
                "span",
                marked_source,
                marked_target,
                (
                    {
                        "id": "span",
                        "mode": "range",
                        "source_start": source_map[item.start],
                        "source_end": source_map[item.end],
                    },
                ),
            )
        )
        rows: list[dict[str, Any]] = [
            row for row in result.placements if row["status"] == "aligned"
        ]
        if not rows:
            return None
        offsets = {marked: plain for plain, marked in enumerate(target_map)}
        # A quote that cuts through an object token has no position in the real text.
        start, end = offsets.get(rows[0]["target_start"]), offsets.get(rows[0]["target_end"])
        return None if start is None or end is None or start >= end else (start, end)


def _object_position(text: str, index: int) -> int:
    position = -1
    for _ in range(index + 1):
        position = text.index(OBJECT_CHAR, position + 1)
    return position


def _plain_offset(text: str, position: int) -> int:
    return position - text.count(OBJECT_CHAR, 0, position)


def _insert_object(
    source: RichText, target: RichText, item: Placeholder, plain_offset: int
) -> RichText:
    """Insert at a boundary in source order among objects already there, shifting spans.

    A span around the whole source keeps the object inside, even at the edge of the text.
    """
    order = {own.key: number for number, own in enumerate(source.placeholders)}
    objects = iter(target.placeholders)
    position = seen = 0
    for char in target.text:
        if char != OBJECT_CHAR:
            if seen == plain_offset:
                break
            seen += 1
        elif order.get(next(objects).key, -1) > order[item.key] and seen == plain_offset:
            break
        position += 1
    index = target.text.count(OBJECT_CHAR, 0, position)
    length = len(target.text)
    around = {own.key for own in whole_spans(source)}

    def shifted(span: Span) -> Span:
        if span.key in around and (span.start, span.end) == (0, length):
            return replace(span, end=length + 1)
        return replace(
            span,
            start=span.start + (span.start >= position),
            end=span.end + (span.end > position),
        )

    return RichText(
        target.text[:position] + OBJECT_CHAR + target.text[position:],
        (*target.placeholders[:index], item, *target.placeholders[index:]),
        tuple(map(shifted, target.spans)),
        tuple(other for other in target.unresolved if other.key != item.key),
    )


def _around_objects(source: RichText, target: RichText, item: Span) -> tuple[int, int] | None:
    """Place a span that only contains objects around the same objects in the translation."""
    if any(char.isalnum() for char in source.text[item.start : item.end]):
        return None
    first = source.text.count(OBJECT_CHAR, 0, item.start)
    count = source.text.count(OBJECT_CHAR, item.start, item.end)
    wanted = {own.key for own in source.placeholders[first : first + count]}
    positions = [
        _object_position(target.text, index)
        for index, own in enumerate(target.placeholders)
        if own.key in wanted
    ]
    if not wanted or len(positions) != len(wanted):
        return None
    start, end = min(positions), max(positions) + 1
    between = target.text[start:end]
    if between.count(OBJECT_CHAR) != count or any(char.isalnum() for char in between):
        return None
    return start, end


def _tokens(source: RichText, target: RichText) -> dict[str, str]:
    literal = source.text + target.text
    return {
        item.key: object_marker(f"o{index}", literal)
        for index, item in enumerate(source.placeholders)
    }


def _marked(value: RichText, tokens: dict[str, str]) -> tuple[str, list[int]]:
    """Return the text with objects as tokens, and each original offset's new position."""
    parts = []
    offsets = [0]
    objects = iter(value.placeholders)
    for char in value.text:
        part = tokens.get(next(objects).key, "") if char == OBJECT_CHAR else char
        parts.append(part)
        offsets.append(offsets[-1] + len(part))
    return "".join(parts), offsets

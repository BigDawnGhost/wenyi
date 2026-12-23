"""Map validated unit ranges to their owning adapter's contiguous text fields."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import TypeVar

from ..text.editor import TextChange

Key = TypeVar("Key")


def split_changes(
    fields: Iterable[tuple[Key | None, str]], changes: list[TextChange]
) -> Iterator[tuple[Key, str, str]]:
    """None denotes a protected separator. Never infer a new boundary inside a replacement."""
    offset = 0
    ordered = sorted(changes, key=lambda item: item.start, reverse=True)
    for key, original in fields:
        stop = offset + len(original)
        result = original
        for change in ordered:
            start, end = max(offset, change.start), min(stop, change.end)
            if start >= end:
                continue
            if key is None:
                raise ValueError(
                    f"Cannot change a protected field or line break: {change.expected!r}"
                )
            value = change.value
            if start != change.start or end != change.end:
                if len(value) != change.end - change.start:
                    raise ValueError(
                        "Ambiguous replacement across markup or segment boundaries: "
                        f"{change.expected!r}"
                    )
                value = value[start - change.start : end - change.start]
            result = result[: start - offset] + value + result[end - offset :]
        if key is not None and result != original:
            yield key, original, result
        offset = stop
    if any(change.end > offset for change in changes):
        raise ValueError("Text range outside the saved fields")

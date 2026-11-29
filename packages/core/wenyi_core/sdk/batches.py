"""Build your own batches and rolling context without a book or model client."""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterable
from itertools import islice

from ..ingest.tokens import group_by_source_tokens, render_recent_translations
from .steps import Passage

Batcher = Callable[[tuple[Passage, ...], int], Iterable[Iterable[Passage]]]
__all__ = ["Batcher", "batch_passages", "iter_batches", "recent_context"]


def iter_batches(
    passages: Iterable[Passage], *, size: int
) -> Generator[tuple[Passage, ...], None, None]:
    """Pull at most size passages per iteration. No prefetch, model calls or automatic stages."""
    if type(size) is not int or size <= 0:
        raise ValueError("Streaming batch size must be a positive integer")
    stream = iter(passages)
    seen: set[str] = set()
    while group := tuple(islice(stream, size)):
        for p in group:
            if not isinstance(p, Passage):
                raise TypeError("Streaming batches require Passage instances")
            if p.id in seen:
                raise ValueError(f"Duplicate passage ID in stream: {p.id}")
            seen.add(p.id)
        yield group


def batch_passages(
    passages: Iterable[Passage], max_tokens: int, *, batcher: Batcher | None = None
) -> tuple[tuple[Passage, ...], ...]:
    """Group but never edit or reorder passages; source segmentation is a reader operation."""
    if type(max_tokens) is not int or max_tokens <= 0:
        raise ValueError("A batch token budget must be a positive integer")
    rows = tuple(passages)
    if len({row.id for row in rows}) != len(rows):
        raise ValueError("Duplicate passage IDs in input")
    if batcher is None:
        return tuple(tuple(group) for group in group_by_source_tokens(rows, max_tokens))
    groups = tuple(tuple(group) for group in batcher(rows, max_tokens))
    if any(not group for group in groups) or tuple(p for group in groups for p in group) != rows:
        raise ValueError("A batcher must partition all passages in their original order, unchanged")
    return groups


def recent_context(preceding: Iterable[Passage], max_tokens: int) -> str:
    """Render the translated suffix of preceding passages, supplied in book order."""
    if type(max_tokens) is not int or max_tokens < 0:
        raise ValueError("A context budget must be a nonnegative integer")
    return render_recent_translations((p.target for p in reversed(tuple(preceding))), max_tokens)

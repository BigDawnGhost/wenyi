"""Compose synchronous, in-memory text steps without a project or model client."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace

__all__ = ["Passage", "TextStep", "apply_step", "edit_targets", "select_passages"]


@dataclass(frozen=True)
class Passage:
    """A caller-identified source passage and its current candidate, if any."""

    id: str
    source: str
    target: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("Passage ID must be a nonempty string")
        if not isinstance(self.source, str):
            raise TypeError("Passage source must be a string")
        if self.target is not None and not isinstance(self.target, str):
            raise TypeError("Passage target must be a string or None")


TextStep = Callable[[tuple[Passage, ...]], Mapping[str, str]]


def _select(
    passages: Iterable[Passage], only: Collection[str] | None
) -> tuple[tuple[Passage, ...], tuple[Passage, ...]]:
    batch = tuple(passages)
    if not all(isinstance(p, Passage) for p in batch):
        raise TypeError("Text steps take Passage instances")
    ids = {p.id for p in batch}
    if len(ids) != len(batch):
        raise ValueError("Duplicate passage ID in batch")
    if isinstance(only, str):
        only = (only,)
    wanted = ids if only is None else set(only)
    if unknown := wanted - ids:
        raise ValueError(f"Unknown passage IDs: {sorted(unknown)}")
    return batch, tuple(p for p in batch if p.id in wanted)


def _merge(
    batch: tuple[Passage, ...], selected: tuple[Passage, ...], result: Mapping[str, str]
) -> tuple[Passage, ...]:
    if not isinstance(result, Mapping):
        raise TypeError("A text step must return a mapping of passage IDs to target strings")
    targets = dict(result)
    if targets.keys() != {p.id for p in selected}:
        raise ValueError("A text step must return exactly the selected passage IDs")
    if not all(isinstance(target, str) for target in targets.values()):
        raise TypeError("A text step must return a string for every selected passage")
    return tuple(
        replace(p, target=targets[p.id]) if p.id in targets and targets[p.id] != p.target else p
        for p in batch
    )


def apply_step(
    passages: Iterable[Passage], step: TextStep, *, only: Collection[str] | None = None
) -> tuple[Passage, ...]:
    """Call a step on the selected passages, then merge its targets by ID in input order.

    IDs must be unique within the batch. Unchanged passages are returned as is,
    and an empty selection is a no-op. A step exception or an invalid result
    leaves all input passages unchanged.
    """
    batch, selected = _select(passages, only)
    return _merge(batch, selected, step(selected)) if selected else batch


def select_passages(
    passages: Iterable[Passage], only: Collection[str] | None = None
) -> tuple[Passage, ...]:
    """Select stable IDs in original order; reject unknown or ambiguous IDs."""
    return _select(passages, only)[1]


def edit_targets(passages: Iterable[Passage], changes: Mapping[str, str]) -> tuple[Passage, ...]:
    """Apply only the supplied candidate edits, without inference or project writes."""
    batch, selected = _select(passages, changes.keys())
    return _merge(batch, selected, changes)

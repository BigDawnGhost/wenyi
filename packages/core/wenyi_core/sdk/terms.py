"""Import a host-owned glossary without opening a database or adopting candidates."""

from collections.abc import Callable, Collection, Iterable, Mapping
from copy import deepcopy

from ..models.glossary import GlossaryTerm
from .steps import Passage, select_passages

GlossaryInput = Mapping[str, str] | Iterable[GlossaryTerm]
TermExtractor = Callable[[tuple[Passage, ...], tuple[GlossaryTerm, ...]], GlossaryInput]
__all__ = ["GlossaryInput", "GlossaryTerm", "TermExtractor", "collect_terms", "term_snapshot"]


def term_snapshot(terms: GlossaryInput) -> tuple[GlossaryTerm, ...]:
    """Capture ordered mappings or rich terms, detaching the caller's mutable data."""
    if isinstance(terms, Mapping):
        mapped = []
        for source, target in terms.items():
            if (
                not isinstance(source, str)
                or not source.strip()
                or not isinstance(target, str)
                or not target.strip()
            ):
                raise ValueError("Glossary mappings require nonblank source and target strings")
            mapped.append(GlossaryTerm(source=source, target=target))
        return tuple(mapped)
    if isinstance(terms, (str, bytes)):
        raise TypeError("Supply a mapping or an iterable of GlossaryTerm values")
    snapshot = tuple(terms)
    if not all(isinstance(t, GlossaryTerm) for t in snapshot):
        raise TypeError("Supply a mapping or an iterable of GlossaryTerm values")
    return deepcopy(snapshot)


def collect_terms(
    passages: Iterable[Passage],
    extractor: TermExtractor,
    *,
    only: Collection[str] | None = None,
    glossary_terms: GlossaryInput = (),
) -> tuple[GlossaryTerm, ...]:
    """Call a host-supplied extractor on exactly this selection. No default prompt or writes."""
    selected = select_passages(passages, only)
    if not selected:
        return ()
    return term_snapshot(extractor(selected, term_snapshot(glossary_terms)))

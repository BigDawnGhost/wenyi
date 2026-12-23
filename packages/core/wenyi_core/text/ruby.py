"""Ruby reading markers shared by document ingestion, matching and rendering."""

from __future__ import annotations

import re
from collections.abc import Callable

RUBY_MARK_LEFT = "〘"


RUBY_MARK_RIGHT = "〙"


_RUBY_MARK_RE = re.compile(r"〘(?!object:)[^〙]*〙")


def strip_ruby_markers(text: str) -> str:
    """Strip pronunciation hints, reserving object markers for validated object restoration."""
    if not text or RUBY_MARK_LEFT not in text:
        return text
    return _RUBY_MARK_RE.sub("", text)


def reading_spans(text: str) -> list[tuple[int, int]]:
    """Locate every pronunciation hint, including its brackets."""
    return [match.span() for match in _RUBY_MARK_RE.finditer(text)]


def present_readings(
    text: str, references: list[dict[str, str]], show: Callable[[str], str]
) -> tuple[str, list[dict[str, str]]]:
    """Rewrite every reading for the model and move object offsets along with the text."""
    matches = list(_RUBY_MARK_RE.finditer(text))
    if not matches:
        return text, references
    pieces = []
    moved: list[tuple[int, int]] = []  # Original end of each reading and its change in length.
    start = 0
    for match in matches:
        shown = show(match.group()[1:-1])
        pieces += [text[start : match.start()], shown]
        start = match.end()
        moved.append((match.end(), len(shown) - len(match.group())))
    updated = [
        {
            **reference,
            "source_offset": str(
                int(reference["source_offset"])
                + sum(change for end, change in moved if end <= int(reference["source_offset"]))
            ),
        }
        if "source_offset" in reference
        else reference
        for reference in references
    ]
    return "".join((*pieces, text[start:])), updated

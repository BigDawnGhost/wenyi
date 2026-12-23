"""Map validated unit ranges to their owning adapter's contiguous text fields."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterable, Iterator, Sequence
from itertools import accumulate, pairwise
from os.path import commonprefix
from typing import TypeVar

import regex

from ..text.editor import TextChange
from ..text.richtext import OBJECT_CHAR

Key = TypeVar("Key")
# Quotation marks, brackets and notes after a full stop still belong to its sentence.
_CLOSING = rf"\"'”’」』）)\]》〉】{OBJECT_CHAR}"
_SENTENCE = re.compile(rf"(?:[。．！？!?…\n]|\.(?=[\s.{_CLOSING}]|$))+[{_CLOSING}]*")
_REACH = 200  # A sentence is divided only if none ends within this many characters.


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
                    f"Cannot change a line break, object or reading: {change.expected!r}"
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


def divide(parts: Sequence[str], edits: Iterable[tuple[int, int, str]]) -> list[str]:
    """Replace ranges of a text that is kept in parts, and return the parts of the result.

    Only for parts whose boundaries mean nothing to a reader, such as the slices of a long
    paragraph. A boundary outside the edits stays where it is in the text. One inside an edit
    goes to the end of a sentence: the same sentence if the edit has as many as before, or
    else the one nearest to the same share of its length. A part with text never becomes
    blank while another has some, as an export shows the source of a blank part.
    """
    old = "".join(parts)
    text = ""
    copied = 0
    spans = []
    offsets = list(accumulate(map(len, parts)))
    for start, end, value in sorted(edits):
        if any(start < offset < end for offset in offsets):  # What stays needs no boundary.
            start, end, value = _trimmed(old, start, end, value)
        text += old[copied:start]
        spans.append((start, end, len(text), len(text) + len(value)))
        text += value
        copied = end
    text += old[copied:]
    if len(parts) == 1:
        return [text]

    inked = [match.span() for match in regex.finditer(r"\X", text) if _ink(match.group())]
    needed = [_ink(part) for part in parts]
    if inked and len(inked) < sum(needed):
        raise ValueError(
            f"This paragraph is saved in {len(parts)} parts, so that its translation needs at "
            f"least {sum(needed)} characters"
        )
    cuts = [0]
    for index, offset in enumerate(offsets[:-1]):
        low, high = cuts[-1], len(text)
        if inked and needed[index]:
            low = inked[bisect_left(inked, (low, low))][1]
        if inked and (later := sum(needed[index + 1 :])):
            high = inked[-later][0]
        place, exact = _moved(offset, spans, old, text)
        cuts.append(int(place) if exact and low <= place <= high else _cut(text, place, low, high))
    return [text[start:end] for start, end in pairwise([*cuts, len(text)])]


def _trimmed(old: str, start: int, end: int, value: str) -> tuple[int, int, str]:
    """Leave out what the replacement has in common with the text at both of its ends."""
    before = old[start:end]
    head = len(commonprefix([before, value]))
    before, value = before[head:], value[head:]
    tail = len(commonprefix([before[::-1], value[::-1]]))
    return start + head, end - tail, value[: len(value) - tail]


def _ink(text: str) -> bool:
    """Whether a part with this text would show a word: objects are not stored in it."""
    return bool(text.replace(OBJECT_CHAR, "").strip())


def _moved(
    offset: int, spans: Sequence[tuple[int, int, int, int]], old: str, text: str
) -> tuple[float, bool]:
    """Find a position in the edited text, and whether it is exact or lies inside an edit."""
    shift = 0
    for start, end, begin, stop in spans:
        if offset <= start:
            break
        if offset < end:
            before, after = _sentence_ends(old[start:end]), _sentence_ends(text[begin:stop])
            if len(before) != len(after):
                before, after = [], []
            before, after = [0, *before, end - start], [0, *after, stop - begin]
            index = bisect_left(before, offset - start)
            left, right = before[index - 1], before[index]
            share = (offset - start - left) / (right - left)
            return begin + after[index - 1] + share * (after[index] - after[index - 1]), False
        shift = stop - end
    return offset + shift, True


def _sentence_ends(text: str) -> list[int]:
    return [match.end() for match in _SENTENCE.finditer(text)]


def _cut(text: str, ideal: float, low: int, high: int) -> int:
    """Find the best place near ``ideal``: between sentences, words or at least characters."""
    sentences = _sentence_ends(text)
    spaces = [match.start() for match in re.finditer(r"\s+", text)]
    for places in (sentences, spaces):
        inside = [place for place in places if low <= place <= high]
        near = min(inside, key=lambda place: abs(place - ideal), default=None)
        if near is not None and abs(near - ideal) <= _REACH:
            return near
    characters = (match.end() for match in regex.finditer(r"\X", text))
    return min(
        (place for place in characters if low <= place <= high),
        key=lambda place: abs(place - ideal),
        default=low,
    )

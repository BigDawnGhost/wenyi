"""Locate translated ranges from the text itself, before a model is asked.

Two observations need no language knowledge. Text the translation kept, such as a
citation or a variable, stands in it literally. And when a range covers most of the
passage, the short remainder is easier to locate, and the range is what it leaves over.
Every function returns ``None`` when the text does not settle the position.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

Range = tuple[int, int]

# Translations change the width and shape of punctuation. The mapping is one to one, so
# offsets in folded text are offsets in the text itself.
_FOLD = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
for _plain, _variants in {
    ".": "。",
    ",": "、",
    '"': "“”„«»「」『』",
    "'": "‘’‚‹›",
    "[": "〔【",
    "]": "〕】",
    "-": "–—―−",
    " ": "\u3000",
}.items():
    _FOLD.update({ord(char): ord(_plain) for char in _variants})

_SEPARATORS = frozenset(".,:;-")
_BRACKETS = {"(": ")", "[": "]"}
_TOKEN = re.compile("〘[^〘〙]*〙")
_CONTEXT = 40


def unchanged_range(source: str, start: int, end: int, target: str) -> Range | None:
    """Find the source text ``start:end`` where the translation kept it literally.

    Repeated text is told apart by the unchanged letters around it, then by order when
    both passages repeat it equally often and no surrounding text contradicts the order.
    """
    source, target = source.translate(_FOLD), target.translate(_FOLD)
    first, last = _core(source, start, end)
    text = source[first:last]
    if not text or not _is_kept_text(text, source, target):
        return None
    origins, matches = _occurrences(source, text), _occurrences(target, text)
    if first not in origins or not matches:
        return None
    index = origins.index(first)
    choice = _choose(source, origins, target, matches, len(text), index)
    if choice is None:
        return None
    begin = matches[choice]
    stop = begin + len(text)
    if _is_gloss(target, begin, stop) and not _is_gloss(source, first, last):
        return None  # "注意力（attention）": the range belongs to the translated term too.
    # The range may own punctuation at its edges: "[12]" or "2021).".
    while first > start and begin and source[first - 1] == target[begin - 1]:
        first, begin = first - 1, begin - 1
    while last < end and stop < len(target) and source[last] == target[stop]:
        last, stop = last + 1, stop + 1
    return begin, stop


def remainder(source: str, start: int, end: int) -> tuple[Range, ...] | None:
    """Return the worded parts outside a range that covers most of the passage."""
    if _weight(source[start:end]) <= _weight(source[:start]) + _weight(source[end:]):
        return None
    parts = (_core(source, 0, start), _core(source, end, len(source)))
    return tuple(part for part in parts if part[0] < part[1])


def range_beside(
    source: str, start: int, end: int, target: str, parts: Sequence[Range]
) -> Range | None:
    """Return what the located translations of the ``remainder`` leave over in the target.

    The parts must stand at the edges, on either side since translations reorder clauses;
    otherwise the range would be interrupted. Punctuation outside the range stays outside.
    """
    source, target = source.translate(_FOLD), target.translate(_FOLD)
    low, high = 0, len(target)
    pending = sorted(_core(target, *part) for part in parts)
    while pending and not _has_text(target[low : pending[0][0]]):
        low = pending.pop(0)[1]
    while pending and not _has_text(target[pending[-1][1] : high]):
        high = pending.pop()[0]
    if pending or low >= high:
        return None
    first, last = _core(source, start, end)
    left = _core(source, 0, start)[1] if _has_text(source[:start]) else 0
    right = _core(source, end, len(source))[0]
    inner = _core(target, low, high)
    # Where the source ends a sentence, a comma means that only half of the rest was found.
    if (left and _ends_sentence(source[left:first]) > _ends_sentence(target[low : inner[0]])) or (
        right < len(source)
        and _ends_sentence(source[last:right]) > _ends_sentence(target[inner[1] : high])
    ):
        return None
    before, after = source[left:start], source[end:right]
    # The left edge is the right edge of the reversed text.
    head = _inner_length(target[low:high][::-1], before[::-1], owns_edge=first > start)
    tail = _inner_length(target[low:high], after, owns_edge=last < end)
    if head is None or tail is None:
        return None
    low, high = high - head, low + tail
    return (low, high) if low < high and _has_text(target[low:high]) else None


def _is_text(char: str) -> bool:
    # Object tokens are indivisible: their brackets are not punctuation.
    return char.isalnum() or char in "〘〙"


def _has_text(value: str) -> bool:
    return any(map(_is_text, value))


def _weight(value: str) -> int:
    return sum(map(str.isalnum, _TOKEN.sub("", value)))


def _core(value: str, start: int, end: int) -> Range:
    """Drop spaces and punctuation from the edges of a range."""
    while start < end and not _is_text(value[start]):
        start += 1
    while end > start and not _is_text(value[end - 1]):
        end -= 1
    return start, end


def _ends_sentence(gap: str) -> bool:
    return any(char in ".!?…" for char in gap)


def _script(char: str) -> str:
    """Name the script of a letter. Chinese, Japanese and Korean share characters."""
    return "WIDE" if ord(char) >= 0x2E80 else unicodedata.name(char, "").partition(" ")[0]


def _is_kept_text(text: str, source: str, target: str) -> bool:
    """Tell kept text from a word that only looks the same, like "or" in French.

    Letters of another script than the translation's own can only have been kept. In a
    shared script, a number or a name of several words is distinctive enough.
    """
    if any(map(str.isdigit, text)):
        return True
    known = {_script(char) for char in source if char.isalpha()}
    letters = [_script(char) for char in target if char.isalpha()]
    added = [script for script in letters if script not in known]
    # A lone Greek letter or ordinal sign does not make a French sentence Greek.
    if "WIDE" in added or len(added) * 2 > len(letters):
        return True
    return len(text.split()) > 1 and any(map(str.isupper, text))


def _occurrences(value: str, text: str) -> list[int]:
    """Find whole words only: neither "3" in "3.2" nor "A" in "AB", but "A" in "矩阵A"."""
    found = []
    start = value.find(text)
    while start >= 0:
        end = start + len(text)
        before, after = value[max(0, start - 2) : start], value[end : end + 2]
        if not (
            _joined(before[-1:], text[0])
            or _joined(text[-1], after[:1])
            or (text[0].isdigit() and before[-1:] in {".", ","} and before[:1].isdigit())
            or (text[-1].isdigit() and after[:1] in {".", ","} and after[1:].isdigit())
        ):
            found.append(start)
        start = value.find(text, start + 1)
    return found


def _joined(left: str, right: str) -> bool:
    return left.isalnum() and right.isalnum() and left < "\u2e80" and right < "\u2e80"


def _is_gloss(value: str, start: int, end: int) -> bool:
    return _BRACKETS.get(value[start - 1 : start]) == value[end : end + 1] != ""


def _choose(
    source: str, origins: list[int], target: str, matches: list[int], size: int, index: int
) -> int | None:
    """Pick the match of one occurrence, or nothing when the evidence is not conclusive."""
    if len(origins) == len(matches) == 1:
        return 0
    scores = [
        [_shared_context(source, origin, target, match, size) for match in matches]
        for origin in origins
    ]
    best = max(scores[index])
    choice = scores[index].index(best)
    rivals = [score for score in scores[index] if score == best]
    rivals += [row[choice] for row in scores if row[choice] >= best]
    if best and len(rivals) == 2:  # The pair itself, once from each side.
        return choice
    if len(origins) != len(matches):
        return None
    in_order = all(
        scores[i][i] == max(scores[i]) == max(row[i] for row in scores) for i in range(len(origins))
    )
    return index if in_order else None


def _shared_context(source: str, origin: int, target: str, match: int, size: int) -> int:
    """Count the unchanged letters that directly surround two occurrences."""
    left = _shared(
        source[max(0, origin - _CONTEXT) : origin][::-1],
        target[max(0, match - _CONTEXT) : match][::-1],
    )
    origin, match = origin + size, match + size
    return left + _shared(source[origin : origin + _CONTEXT], target[match : match + _CONTEXT])


def _shared(left: str, right: str) -> int:
    count = 0
    for one, other in zip(left, right):
        if one != other:
            break
        count += one.isalnum()
    return count


def _inner_length(value: str, outside: str, *, owns_edge: bool) -> int | None:
    """Return the length of ``value`` without the trailing punctuation outside a range.

    ``outside`` is the punctuation next to the range in the source. ``owns_edge`` says that
    the range itself ends with punctuation, so nothing more than that can be removed.
    """
    outside = "".join(outside.split())
    size = len(value.rstrip())
    if outside and value[:size].endswith(outside):
        size -= len(outside)
    elif set(outside) - _SEPARATORS:
        return None  # A bracket or quote changed: only one of a pair could be removed.
    while size and (value[size - 1].isspace() or not owns_edge and value[size - 1] in _SEPARATORS):
        size -= 1
    return size


__all__ = ["Range", "range_beside", "remainder", "unchanged_range"]

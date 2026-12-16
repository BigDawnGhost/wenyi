"""Shared token budget helper for segment packing and long-paragraph splits.

Uses a fixed tiktoken encoding (``cl100k_base``) as a universal estimator so batch
sizes track model context more closely than raw character counts, without binding
to any one provider's private tokenizer.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable
from functools import lru_cache
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    import tiktoken

ENCODING_NAME = "cl100k_base"
_T = TypeVar("_T")

# Common sentence-ending punctuation used for splitting long paragraphs.
_SENT_SPLIT = re.compile(r"(?<=[。．.!！？!?…\n])")


@lru_cache(maxsize=1)
def _encoding() -> "tiktoken.Encoding":
    # Imported on first use: loading the vocabulary costs far more than a CLI start.
    import tiktoken

    return tiktoken.get_encoding(ENCODING_NAME)


def count_tokens(text: str) -> int:
    """Return the cl100k_base token count for ``text`` (0 for empty)."""
    if not text:
        return 0
    return len(_encode(text))


def _encode(text: str) -> list[int]:
    """Treat control-token spellings such as <|endoftext|> as the ordinary text they are."""
    return _encoding().encode(text, disallowed_special=())


def group_by_budget(
    items: Iterable[_T],
    budget: int,
    *,
    size: Callable[[_T], int],
    max_items: int | None = None,
) -> list[list[_T]]:
    """Group items in order into consecutive batches whose sizes add up to at most ``budget``.

    An item starts a new batch when adding it would exceed ``budget`` or the batch already
    holds ``max_items``. An item larger than the budget forms a batch of its own. Requests are
    built from these batches, so the boundaries belong to cache identity: keep them stable.
    """
    groups: list[list[_T]] = []
    current: list[_T] = []
    used = 0
    for item in items:
        amount = size(item)
        full = max_items is not None and len(current) >= max_items
        if current and (full or used + amount > budget):
            groups.append(current)
            current, used = [], 0
        current.append(item)
        used += amount
    if current:
        groups.append(current)
    return groups


def split_balanced_tokens(text: str, max_tokens: int) -> list[str]:
    """Split losslessly into balanced, token-bounded chunks in source order.

    Start with ceil(tokens / budget) chunks, adjusting cuts to complete UTF-8 characters.
    Recheck each decoded chunk: tokenization can change at a new string boundary. If
    character boundaries prevent that partition, try one more chunk and rebalance.
    """
    if max_tokens <= 0:
        raise ValueError("Token budget must be positive")
    if not text:
        return []
    encoding = _encoding()
    tokens = _encode(text)
    total = len(tokens)
    if total <= max_tokens:
        return [text]

    source = text.encode("utf-8")
    byte_offsets = [0]
    boundaries = []
    for index, token in enumerate(tokens, 1):
        end = byte_offsets[-1] + len(encoding.decode_single_token_bytes(token))
        byte_offsets.append(end)
        # A token can end inside a multibyte character; never decode such a slice.
        if end == len(source) or source[end] & 0xC0 != 0x80:
            boundaries.append(index)

    minimum = (total + max_tokens - 1) // max_tokens
    for parts in range(minimum, len(boundaries) + 1):
        chunks: list[str] = []
        start = 0
        for remaining in range(parts, 0, -1):
            target = start + (total - start) // remaining
            lower = max(start + 1, total - (remaining - 1) * max_tokens)
            upper = min(start + max_tokens, total - remaining + 1)
            candidates = boundaries[
                bisect_left(boundaries, lower) : bisect_right(boundaries, upper)
            ]
            for end in sorted(
                candidates,
                key=lambda end: (
                    abs(end - target),
                    abs((end - start) * remaining - (total - start)),
                    end,
                ),
            ):
                chunk = source[byte_offsets[start] : byte_offsets[end]].decode("utf-8")
                if count_tokens(chunk) <= max_tokens:
                    chunks.append(chunk)
                    start = end
                    break
            else:
                break
        if start == total:
            return chunks
    raise ValueError("Token budget is too small to split text at complete Unicode characters")


def _prefix_within_tokens(text: str, max_tokens: int) -> int:
    """Largest character end index with ``count_tokens(text[:end]) <= max_tokens``.

    Prefers a nearby whitespace cut when one exists inside the token-safe prefix so
    hard mid-word splits remain a last resort.
    """
    if not text:
        return 0
    if max_tokens <= 0:
        return 0
    if count_tokens(text) <= max_tokens:
        return len(text)

    low, high = 1, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if count_tokens(text[:mid]) <= max_tokens:
            low = mid
        else:
            high = mid - 1
    end = low
    # Prefer breaking on whitespace inside the safe prefix when the remainder is long.
    for sep in (" ", "\t", "\n"):
        cut = text.rfind(sep, 0, end + 1)
        if cut > 0:
            return cut
    return end


def _split_oversized_sentence(text: str, max_tokens: int) -> list[str]:
    """Split an oversized sentence within the token budget; hard-split only as a fallback."""
    chunks: list[str] = []
    rest = text
    while rest and count_tokens(rest) > max_tokens:
        cut = _prefix_within_tokens(rest, max_tokens)
        if cut <= 0:
            # A single token wider than the budget cannot shrink further; emit one codepoint.
            cut = max(1, min(len(rest), 1))
        chunks.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        chunks.append(rest)
    return chunks


def split_sentences(text: str, max_tokens: int) -> list[str]:
    """Greedily group sentences by token length, falling back for oversized sentences.

    Splitting is lossless: joining the chunks restores the text exactly.
    """
    chunks: list[str] = []
    cur = ""
    for part in _SENT_SPLIT.split(text):
        if not part:
            continue
        part_tokens = count_tokens(part)
        if part_tokens > max_tokens:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.extend(_split_oversized_sentence(part, max_tokens))
            continue
        if cur and count_tokens(cur + part) > max_tokens:
            chunks.append(cur)
            cur = ""
        cur += part
    if cur:
        chunks.append(cur)
    return chunks or [text]


def render_recent_translations(targets: Iterable[str | None], max_tokens: int) -> str:
    """Read formal targets newest first, then render a contiguous suffix in source order.

    Include complete paragraphs and their newline separators while they fit. If the newest
    nonempty paragraph alone is oversized, use a Unicode-safe tail of that paragraph. Empty
    completed targets are skipped; a pending target ends the contiguous translated history.
    The iterable is consumed lazily, so older chapters need not be loaded once the window fills.
    """
    if max_tokens <= 0:
        return ""
    rendered = ""
    for target in targets:
        if target is None:
            break
        if not target.strip():
            continue
        candidate = f"{target}\n{rendered}" if rendered else target
        tokens = count_tokens(candidate)
        if tokens <= max_tokens:
            rendered = candidate
            if tokens == max_tokens:
                break
            continue
        if not rendered:
            # Slice codepoints, not token bytes: a CJK character or emoji can span tokens.
            low, high = 0, len(target)
            while low < high:
                middle = (low + high + 1) // 2
                if count_tokens(target[-middle:]) <= max_tokens:
                    low = middle
                else:
                    high = middle - 1
            rendered = target[-low:] if low else ""
        break
    return rendered

"""Choose passages that represent a whole text, such as for an analysis of its style."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable

from .richtext import RichText
from .tokens import count_tokens, split_text
from .units import Unit, unit_list

_TITLE_LIMIT = 80


def sample_text(
    units: Iterable[Unit | RichText | str],
    tokens: int = 6000,
    *,
    windows: int = 5,
    labeled: bool = True,
) -> str:
    """Return about ``tokens`` tokens of running text from across ``units``.

    Plain texts count as units with the role ``body``. Only units with the role ``body`` count, unless there are none. A body that fits is returned
    whole. Otherwise the sample is ``windows`` passages from evenly spread points of the body,
    for five at 10, 30, 50, 70 and 90 percent. A passage is consecutive paragraphs of one
    ``group``; it cuts a paragraph only at the end of a sentence, and only where it would
    otherwise stay short. With ``labeled``, each passage begins with a line that gives its
    position and the nearest title before it.
    """
    if tokens <= 0 or windows <= 0:
        raise ValueError("tokens and windows must be positive")
    units = [unit if isinstance(unit, Unit) else Unit(unit) for unit in unit_list(units)]
    texts = {index: _plain(unit.text) for index, unit in enumerate(units)}
    filled = [index for index in texts if texts[index].strip()]
    body = [index for index in filled if units[index].role == "body"] or filled
    sizes = [count_tokens(texts[index]) for index in body]
    total = sum(sizes)
    if total <= tokens:
        return "\n".join(texts[index] for index in body)
    starts = [0]
    for size in sizes[:-1]:
        starts.append(starts[-1] + size)
    share = max(1, tokens // windows)
    taken: set[int] = set()
    passages = []
    for window in range(windows):
        point = (2 * window + 1) / (2 * windows)
        first = bisect_right(starts, point * total) - 1
        if first in taken:
            continue
        group = units[body[first]].group
        pieces: list[str] = []
        used = 0
        position = first
        while position < len(body) and position not in taken:
            if units[body[position]].group != group:
                break
            text, size = texts[body[position]], sizes[position]
            taken.add(position)
            if used + size > share:
                if pieces and used >= share // 2:
                    taken.discard(position)
                    break
                pieces.append(split_text(text, share - used)[0])
                break
            pieces.append(text)
            used += size
            position += 1
        passage = "\n".join(pieces)
        if labeled:
            passage = f"{_label(units, body[first], point)}\n{passage}"
        passages.append(passage)
    return "\n\n".join(passages)


def _label(units: list[Unit], index: int, point: float) -> str:
    """Name a passage by its position in the body and the title it falls under."""
    where = f"Sample at about {round(point * 100)}% of the text"
    group = units[index].group
    for earlier in reversed(units[:index]):
        if earlier.group != group:
            break
        if earlier.role == "title" and (title := " ".join(_plain(earlier.text).split())):
            if len(title) > _TITLE_LIMIT:
                title = title[: _TITLE_LIMIT - 1].rstrip() + "…"
            return f"【{where}, under “{title}”】"
    return f"【{where}】"


def _plain(text: RichText) -> str:
    """Readable text: objects without text of their own are left out."""
    return str(text)

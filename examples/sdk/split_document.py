"""Parse a text file, keep its source slots, and edit just one slice without inference."""

from pathlib import Path
from tempfile import TemporaryDirectory

from wenyi_core.config import Config
from wenyi_core.sdk.documents import parse_book
from wenyi_core.sdk.steps import apply_step


def split_once(source: str) -> tuple[str, ...]:
    # Retain the separator so the slices reconstruct the original paragraph exactly.
    first, separator, rest = source.partition(". ")
    return (first + separator, rest) if separator and rest else (source,)


with TemporaryDirectory() as directory:
    path = Path(directory) / "tideline.txt"
    path.write_text("The tide turned. The boats left.", encoding="utf-8")
    book = parse_book(path, Config(source_lang="en", target_lang="zh"), segmenter=split_once)
    passages = book.passages()
    assert tuple(p.source for p in passages) == ("The tide turned. ", "The boats left.")
    drafts = apply_step(
        passages, lambda selected: {selected[0].id: "船离开了。"}, only=passages[1].id
    )
    revised = book.with_passages(drafts)
    assert [p.target for p in revised.passages()] == [None, "船离开了。"]
    assert all(p.target is None for p in book.passages())

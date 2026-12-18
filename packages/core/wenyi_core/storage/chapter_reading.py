"""Chapter read projections, separate from mutable domain models."""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Protocol, runtime_checkable

from ..models.document import Chapter
from .protocol import Storage

ChapterDigestRow = tuple[int, str, object]  # Index, title, raw source_digest metadata.


@runtime_checkable
class ChapterSnapshotReader(Protocol):
    """Optional ordered inventory and chapter bodies from one read snapshot."""

    def read_chapters_snapshot(self) -> AbstractContextManager[Iterator[tuple[dict, Chapter]]]: ...


@contextmanager
def read_chapters(store: Storage) -> Iterator[Iterator[tuple[dict, Chapter]]]:
    """Stream the inventory under the caller's book lock, reusing a snapshot if available."""
    if isinstance(store, ChapterSnapshotReader):
        with store.read_chapters_snapshot() as chapters:
            yield chapters
    else:
        entries = store.load_manifest().get("chapters", [])
        yield (
            (entry, store.load_chapter(entry["index"]))
            for entry in entries
            if isinstance(entry.get("index"), int)
        )


class ChapterNotFound(FileNotFoundError):
    """A chapter in the saved inventory has no corresponding body."""

    def __init__(self, index: int) -> None:
        self.index = index
        super().__init__(f"chapter {index} not found")


# Match Python str.strip(), including non-ASCII whitespace, on both SQL adapters.
SOURCE_WHITESPACE = "".join(chr(code) for code in range(0x3001) if chr(code).isspace())
MAX_WINDOW = 256


def validate_window(offset: int, limit: int) -> None:
    if offset < 0 or not 1 <= limit <= MAX_WINDOW:
        raise ValueError("Invalid chapter window")


class ChapterReader(Protocol):
    """Return bounded projections without constructing a full Chapter or Document."""

    def read_chapter_window(
        self,
        ci: int,
        *,
        offset: int,
        limit: int,
        around: int | None = None,
        parsed: dict | None = None,
    ) -> dict: ...

    def read_chapter_targets(self, ci: int, indices: list[int]) -> list[dict]: ...

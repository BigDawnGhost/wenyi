"""Read books and bridge rich document segments to in-memory text steps."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..ingest.source_hash import source_sha256
from ..models.document import KIND_TEXT, Document, Segment, uses_epub_template
from .steps import Passage

if TYPE_CHECKING:
    from ..config import Config

__all__ = ["ParsedBook", "ReadRequest", "ReadResult", "Reader", "Segmenter", "parse_book"]

_ALIGNMENT_FIELDS = {"placements", "target_digest", "object_repairs"}


@dataclass(frozen=True)
class ReadRequest:
    """Source identity, languages and optional caller-selected cache location."""

    source_path: Path
    source_sha256: str
    source_lang: str
    target_lang: str
    cache_dir: Path | None = None


@dataclass(frozen=True)
class ReadResult:
    """A rich document plus an optional writer capability and reader-owned data.

    A custom reader chooses its own versioned ``mapping_format`` for template
    write-back. The SDK snapshots its opaque ``mapping``; use plain scalars,
    bytes, mappings, lists, tuples, or sets, nested as needed.
    """

    document: Document
    mapping_format: str | None = None
    mapping: object = None

    def __post_init__(self) -> None:
        if not isinstance(self.document, Document):
            raise TypeError("ReadResult.document must be a Document")
        if self.mapping_format is not None and (
            not isinstance(self.mapping_format, str) or not self.mapping_format.strip()
        ):
            raise ValueError("mapping_format must be a nonempty string or None")
        if self.mapping_format is None and self.mapping is not None:
            raise ValueError("A reader with mapping data must declare its mapping_format")


Reader = Callable[[ReadRequest], ReadResult]
Segmenter = Callable[[str], Iterable[str]]


@dataclass(frozen=True)
class _SourceBinding:
    identity: str
    mapping: object
    native_reader: bool


@dataclass(frozen=True)
class ParsedBook:
    """A rich, in-memory document bound to the source and template it was read from.

    Treat ``document`` as read-only and use ``with_passages`` to update targets.
    The reader's mapping is snapshotted at parse time and returned as a copy.
    """

    document: Document
    source_path: Path
    source_sha256: str
    cache_dir: Path | None
    mapping_format: str | None
    _binding: _SourceBinding = field(repr=False, compare=False)

    @property
    def mapping(self) -> object:
        """Reader-defined template data, detached from the parse-time snapshot."""
        return deepcopy(self._binding.mapping)

    @property
    def _native_reader(self) -> bool:
        return self._binding.native_reader

    def _validate_backfill_identity(self) -> None:
        actual = _source_identity(
            self.document,
            self.source_path,
            self.source_sha256,
            self.mapping_format,
            self._binding.mapping,
        )
        if actual != self._binding.identity:
            raise ValueError("Document source identity changed; parse the book again")

    def passages(self) -> tuple[Passage, ...]:
        """Return nonblank segments in chapter/segment order with opaque, stable IDs."""
        return _document_passages(self.document, prefix=f"{self._binding.identity}:")

    def with_passages(self, passages: Iterable[Passage]) -> ParsedBook:
        """Merge any subset by ID, preserving all source/backfill metadata and order."""
        self._validate_backfill_identity()
        prefix = f"{self._binding.identity}:"
        current = dict(_indexed_segments(self.document, prefix))
        seen: set[str] = set()
        updates: dict[str, str | None] = {}
        for passage in passages:
            if not isinstance(passage, Passage):
                raise TypeError("with_passages takes Passage instances")
            if passage.id in seen:
                raise ValueError(f"Duplicate passage ID: {passage.id}")
            seen.add(passage.id)
            segment = current.get(passage.id)
            if segment is None:
                raise ValueError(f"Foreign passage ID: {passage.id}")
            if passage.source != segment.source:
                raise ValueError(f"Source text changed for passage {passage.id}")
            if passage.target != segment.target:
                updates[passage.id] = passage.target
        if not updates:
            return self

        document = self.document.model_copy(deep=True)
        for passage_id, segment in _indexed_segments(document, prefix):
            if passage_id in updates:
                segment.target = updates[passage_id]
        return replace(self, document=document)


def _indexed_segments(document: Document, prefix: str) -> Iterator[tuple[str, Segment]]:
    for chapter in document.chapters:
        for segment in chapter.text_segments:
            yield f"{prefix}{chapter.index}:{segment.index}", segment


def _document_passages(document: Document, *, prefix: str = "") -> tuple[Passage, ...]:
    return tuple(
        Passage(passage_id, segment.source, segment.target)
        for passage_id, segment in _indexed_segments(document, prefix)
    )


def _capture_mapping(value: object) -> object:
    # Normalize mappings to owned data. Do not store a reader-owned object that
    # can be changed later or rely on its custom copy behavior.
    if value is None or type(value) in (str, bytes, int, float, bool):
        return value
    if isinstance(value, Mapping):
        return {_capture_mapping(key): _capture_mapping(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_capture_mapping(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_capture_mapping(item) for item in value)
    if isinstance(value, set):
        return {_capture_mapping(item) for item in value}
    if isinstance(value, frozenset):
        return frozenset(_capture_mapping(item) for item in value)
    raise TypeError("Reader mapping must contain only plain values and containers")


def _identity_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _mapping_identity(value: object) -> object:
    """Encode captured map data without stringifying keys or losing iteration order."""
    if isinstance(value, bytes):
        return ["bytes", value.hex()]
    if isinstance(value, dict):
        return ["mapping", [[_mapping_identity(k), _mapping_identity(v)] for k, v in value.items()]]
    if isinstance(value, (tuple, list)):
        return [type(value).__name__, [_mapping_identity(item) for item in value]]
    if isinstance(value, (set, frozenset)):
        return [
            type(value).__name__,
            sorted((_mapping_identity(item) for item in value), key=_identity_json),
        ]
    return value


def _source_identity(
    doc: Document, path: Path, digest: str, mapping_format: str | None, mapping: object
) -> str:
    # Seal the ordered rich source, not just segment text/anchors. A template
    # can use chapter/template metadata, EPUB resource records, DOCX cell
    # locations, PDF rows, or future source metadata fields.
    identity = hashlib.sha256()

    def record(*parts: object) -> None:
        identity.update(_identity_json(parts).encode("ascii"))
        identity.update(b"\n")

    record(str(path), digest, mapping_format, _mapping_identity(mapping))
    record(
        "document",
        doc.model_dump(
            mode="json",
            exclude={
                "chapters": True,
                "meta": {
                    "book_title_translated": True,
                    "epub_description_translated": True,
                    "epub_subjects_translated": True,
                    "toc_entries": {"__all__": {"title_translated"}},
                },
            },
        ),
    )
    chapter_indices: set[int] = set()
    for chapter in doc.chapters:
        if chapter.index in chapter_indices:
            raise ValueError(f"Duplicate chapter index: {chapter.index}")
        chapter_indices.add(chapter.index)
        record(
            "chapter",
            chapter.model_dump(
                mode="json", exclude={"segments": True, "meta": {"title_translated"}}
            ),
        )
        segment_indices: set[int] = set()
        for segment in chapter.segments:
            if segment.index in segment_indices:
                raise ValueError(
                    f"Duplicate segment index {segment.index} in chapter {chapter.index}"
                )
            segment_indices.add(segment.index)
            record(
                "segment",
                segment.model_dump(
                    mode="json",
                    exclude={
                        "target": True,
                        "target_before_polish": True,
                        "meta": {
                            "annotations": _ALIGNMENT_FIELDS,
                            "epub_annotations": _ALIGNMENT_FIELDS,
                            "pdf_annotations": _ALIGNMENT_FIELDS,
                            "docx_styles": _ALIGNMENT_FIELDS,
                        },
                    },
                ),
            )
    return identity.hexdigest()


def _read_builtin(
    request: ReadRequest,
    config: Config,
    *,
    segmenter: Segmenter | None,
    mineru_token_resolver: Callable[[], str | None] | None,
) -> ReadResult:
    from ..ingest.segmenter import load_document

    pipeline = config.pipeline
    if request.source_path.suffix.lower() == ".pdf":
        if pipeline.pdf_backend == "babeldoc" and segmenter is not None:
            raise ValueError("Custom splitting is not supported for layout-bound BabelDOC input")
        if request.cache_dir is None:
            raise ValueError("PDF input requires an explicit cache_dir")
    document = load_document(
        str(request.source_path),
        request.source_lang,
        request.target_lang,
        split_segments=config.segment.max_tokens_per_segment if segmenter is None else 0,
        cache_dir=str(request.cache_dir) if request.cache_dir is not None else None,
        source_hash=request.source_sha256,
        pdf_backend=pipeline.pdf_backend,
        babeldoc_bridge_url=pipeline.babeldoc_bridge_url,
        babeldoc_pages=pipeline.babeldoc_pages,
        babeldoc_timeout=pipeline.babeldoc_timeout,
        mineru_token_resolver=mineru_token_resolver,
    )
    if uses_epub_template(document.fmt, document.meta):
        mapping_format = "wenyi:epub@1"
    elif document.meta.get("babeldoc"):
        mapping_format = "wenyi:babeldoc@1"
    elif document.fmt in {"html", "docx"}:
        mapping_format = f"wenyi:{document.fmt}@1"
    else:
        mapping_format = None
    # Built-in anchor/style/session data already lives in the document.
    return ReadResult(document, mapping_format)


def _split_document(document: Document, segmenter: Segmenter, mapping_format: str | None) -> None:
    if mapping_format == "wenyi:babeldoc@1" or document.meta.get("babeldoc"):
        raise ValueError("Custom splitting is not supported for layout-bound BabelDOC input")
    for chapter in document.chapters:
        # Keep reader indices (including sparse indices used in custom mappings).
        # New continuations are ordered by their positions, not by these identifiers.
        next_index = max((segment.index for segment in chapter.segments), default=-1) + 1
        segments: list[Segment] = []
        for segment in chapter.segments:
            if not segment.source.strip():
                segments.append(segment)
                continue
            pieces = segmenter(segment.source)
            if isinstance(pieces, (str, bytes)):
                raise TypeError("A segmenter must return an iterable of source slices, not text")
            chunks = tuple(pieces)
            if (
                not chunks
                or not all(isinstance(chunk, str) and chunk.strip() for chunk in chunks)
                or "".join(chunks) != segment.source
            ):
                raise ValueError(
                    "A segmenter must return nonblank slices that reconstruct the source"
                )
            if len(chunks) == 1:
                segments.append(segment)
                continue
            if "babeldoc_id" in segment.meta:
                raise ValueError(
                    "Custom splitting is not supported for layout-bound BabelDOC input"
                )
            if segment.target is not None or segment.target_before_polish is not None:
                raise ValueError("Cannot split a segment with an existing target")
            segments.append(segment.model_copy(update={"source": chunks[0]}))
            for chunk in chunks[1:]:
                segments.append(
                    Segment(
                        index=next_index,
                        source=chunk,
                        kind=KIND_TEXT,
                        resource_href=segment.resource_href,
                        cont=True,
                    )
                )
                next_index += 1
        chapter.segments = segments


def parse_book(
    path: str | Path,
    config: Config,
    *,
    reader: Reader | None = None,
    segmenter: Segmenter | None = None,
    cache_dir: str | Path | None = None,
    mineru_token_resolver: Callable[[], str | None] | None = None,
) -> ParsedBook:
    """Parse a file without discovering, creating, or updating book workflow state.

    Built-in readers are selected by extension; PDFs use the configured backend
    and require an explicit cache root. A cached MinerU EPUB needs no credentials
    or service call. Built-in readers use the configured token budget unless a
    custom segmenter is supplied; custom readers' boundaries are kept by default.
    A segmenter receives one nonblank source at a time and returns exact,
    ordered, nonblank slices. Return ``(source,)`` to leave a segment unchanged.
    For a custom mapping, its writer is responsible for interpreting continuations.
    """
    source_path = Path(path).absolute()
    digest = source_sha256(source_path)
    cache = Path(cache_dir).absolute() if cache_dir is not None else None
    request = ReadRequest(source_path, digest, config.source_lang, config.target_lang, cache)
    if reader is None:
        result = _read_builtin(
            request, config, segmenter=segmenter, mineru_token_resolver=mineru_token_resolver
        )
        document = result.document
    else:
        result = reader(request)
        if not isinstance(result, ReadResult):
            raise TypeError("A reader must return a ReadResult")
        document = result.document.model_copy(deep=True)
    if result.mapping_format == "wenyi:html@1" and isinstance(
        document.meta.get("chapter_tags"), list
    ):
        # The native policy uses a set. Its iteration order must not change persistent passage IDs.
        document.meta["chapter_tags"] = sorted(document.meta["chapter_tags"])
    document.source_path = str(source_path)
    if segmenter is not None:
        _split_document(document, segmenter, result.mapping_format)
    try:
        mapping = _capture_mapping(result.mapping)
    except RecursionError as error:
        raise ValueError("Reader mapping must not contain cycles") from error
    binding = _SourceBinding(
        _source_identity(document, source_path, digest, result.mapping_format, mapping),
        mapping,
        reader is None,
    )
    try:
        unchanged = source_sha256(source_path) == digest
    except OSError as error:
        raise ValueError("Source is no longer readable after parsing") from error
    if not unchanged:
        raise ValueError("Source changed during parsing; ensure the file is stable and retry")
    return ParsedBook(document, source_path, digest, cache, result.mapping_format, binding)

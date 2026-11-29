"""Generate a chapter edition or backfill a compatible, verified source template."""

from __future__ import annotations

import hashlib
import shutil
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import Literal, cast

from ..assemble.epub_native import resource_specs
from ..assemble.html_source import _html_parse_options
from ..assemble.writer import assemble
from ..atomicio import publish_target
from ..i18n.policy.models import PolicyContext
from ..ingest.docx_reader import read_docx
from ..ingest.epub_reader import read_epub
from ..ingest.html_reader import read_html
from ..ingest.pdf_reader import pdf_cache_epub_path
from ..ingest.source_hash import source_sha256
from ..markup.contexts import annotation_metadata
from ..markup.contracts import ANNOTATION_META_KEY, HTML_ATTRIBUTE_META_KEY
from ..models.document import MINERU_EPUB_DIGEST, Chapter, Document, Segment
from ..storage.run_store import ExportSnapshotStore
from .documents import ParsedBook, _document_passages
from .languages import LanguagePack, resolve_language_policy
from .steps import Passage

__all__ = [
    "BackfillSnapshot",
    "BookBackfiller",
    "BookWriter",
    "EditionChapter",
    "EditionSnapshot",
    "NativeBackfillMapping",
    "NativeBackfillSlot",
    "backfill_book",
    "check_backfill",
    "render_book",
]

_Order = Literal["target_first", "source_first"]
_SUFFIX_FORMATS = {
    ".txt": "txt",
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
    ".epub": "epub",
    ".docx": "docx",
    ".pdf": "pdf",
}
_NATIVE_BACKFILL = {
    "wenyi:epub@1": "epub",
    "wenyi:html@1": "html",
    "wenyi:docx@1": "docx",
    "wenyi:babeldoc@1": "pdf",
}


@dataclass(frozen=True)
class EditionChapter:
    index: int
    title: str
    passages: tuple[Passage, ...]


@dataclass(frozen=True)
class EditionSnapshot:
    """Chapter text and presentation preferences, without source paths, maps or storage."""

    title: str
    source_lang: str
    target_lang: str
    chapters: tuple[EditionChapter, ...]
    bilingual: bool
    order: _Order
    preserve_source_style: bool
    about_page: bool

    @property
    def passages(self) -> tuple[Passage, ...]:
        return tuple(passage for chapter in self.chapters for passage in chapter.passages)


@dataclass(frozen=True)
class NativeBackfillSlot:
    """One passage's logical position in a built-in reader's template mapping.

    Continuations share ``logical_index`` and the first segment's anchor, resource,
    kind and format details. ``logical_index`` counts template slots within the
    chapter, not rendered output nodes. For HTML/EPUB, anchors are reader-assigned
    identifiers, not necessarily literal IDs in the source file.
    """

    passage_id: str
    chapter_index: int
    segment_index: int
    logical_index: int
    continuation: bool
    anchor: str | None
    resource_href: str | None
    kind: str
    details: Mapping[str, object]


@dataclass(frozen=True)
class NativeBackfillMapping:
    """Built-in slots in passage order, plus format-specific template details.

    EPUB details identify package resources and the TOC; HTML details identify
    the parsing policy and human-readable attributes; DOCX slot details identify
    table cells and list groups; BabelDOC details identify the session and rows.
    The callback supplies its own bridge connection, if needed.
    """

    slots: tuple[NativeBackfillSlot, ...]
    details: Mapping[str, object]


@dataclass(frozen=True)
class BackfillSnapshot:
    """Verified template bytes and the matching read-only mapping.

    Native schemas expose a ``NativeBackfillMapping``; a custom reader schema
    exposes its own plain data, with collections frozen. MinerU uses the derived
    EPUB as ``template``; ``source_sha256`` still describes the original PDF.
    """

    edition: EditionSnapshot
    mapping_format: str
    mapping: object
    template: bytes
    source_sha256: str
    template_format: str
    template_sha256: str


BookWriter = Callable[[EditionSnapshot, Path], None]
BookBackfiller = Callable[[BackfillSnapshot, Path], None]


@dataclass(frozen=True)
class _NativeEdition:
    format: str
    bilingual: bool
    order: _Order
    preserve_source_style: bool
    about_page: bool


_FileIdentity = tuple[Path, str]


@dataclass(frozen=True)
class _Backfill:
    source: _FileIdentity
    derived: _FileIdentity | None
    template_format: str
    mapping: object = None

    def verify_files(self) -> None:
        _verify_file(self.source, "Original source")
        if self.derived is not None:
            _verify_file(self.derived, "Derived EPUB template")

    @property
    def template(self) -> _FileIdentity:
        return self.derived or self.source


def _verify_file(identity: _FileIdentity, label: str) -> None:
    path, expected = identity
    try:
        actual = source_sha256(path)
    except OSError as error:
        raise ValueError(f"{label} is missing or unreadable; restore the parsed file") from error
    if actual != expected:
        raise ValueError(f"{label} changed since parsing; restore it or parse again")


def _native_format(destination: Path, format: str | None) -> str:
    inferred = _SUFFIX_FORMATS.get(destination.suffix.lower())
    if inferred is not None and format in (None, inferred):
        return inferred
    if format is not None and inferred is not None:
        raise ValueError(f"Destination suffix does not match the requested {format} format")
    raise ValueError("Unsupported destination suffix; choose a supported edition format")


def _validate_order(order: _Order) -> None:
    if order not in ("target_first", "source_first"):
        raise ValueError("Edition order must be 'target_first' or 'source_first'")


def _protect_destination(destination: Path, *paths: Path | None) -> None:
    if destination.is_dir():
        raise ValueError("Edition destination must be a file, not a directory")
    resolved = destination.resolve()
    for protected in paths:
        if protected is None:
            continue
        if resolved == protected.resolve() or (
            resolved.exists() and protected.exists() and resolved.samefile(protected)
        ):
            raise ValueError(
                "Edition destination must not be the original source or derived template"
            )


def _derived_path(book: ParsedBook, document: Document) -> Path | None:
    if document.fmt != "pdf" or MINERU_EPUB_DIGEST not in document.meta or book.cache_dir is None:
        return None
    return pdf_cache_epub_path(str(book.cache_dir), book.source_sha256)


def _backfill_document(book: ParsedBook) -> Document:
    if not isinstance(book, ParsedBook):
        raise TypeError("Backfill requires a ParsedBook from parse_book")
    return book.document


def _check_native_mapping(
    schema: str, document: Document, derived: Path | None, output_format: str
) -> None:
    if schema == "wenyi:epub@1":
        if not resource_specs(document.meta) or document.fmt not in {"pdf", "epub"}:
            raise ValueError("This book does not have a compatible EPUB resource mapping")
        if document.fmt == "pdf" and derived is None:
            raise ValueError("MinerU backfill requires the parsed source EPUB cache")
    elif document.fmt != output_format:
        raise ValueError("The backfill mapping is incompatible with the original source format")
    elif schema == "wenyi:html@1" and not document.meta.get("html_parse"):
        raise ValueError("HTML backfill requires HTML reader policy and anchors")
    elif schema == "wenyi:babeldoc@1" and not (
        document.meta.get("babeldoc_session_id")
        and document.meta.get("babeldoc_bridge_url")
        and any(s.meta.get("babeldoc_id") for c in document.chapters for s in c.segments)
    ):
        raise ValueError("BabelDOC backfill requires a saved bridge session and paragraph mapping")


def _source_layout(document: Document) -> Document:
    """Join continuations so independently split readers can prove the same source layout."""
    source = document.model_copy(deep=True)
    source.source_path = ""
    if source.fmt == "html" and isinstance(source.meta.get("chapter_tags"), list):
        source.meta["chapter_tags"] = sorted(source.meta["chapter_tags"])
    for chapter in source.chapters:
        merged: list[Segment] = []
        for segment in chapter.segments:
            if segment.cont:
                if (
                    not merged
                    or segment.anchor is not None
                    or segment.resource_href != merged[-1].resource_href
                    or segment.meta
                ):
                    raise ValueError("Incompatible continuation in native backfill mapping")
                merged[-1].source += segment.source
            else:
                segment.index = len(merged)
                segment.target = segment.target_before_polish = None
                merged.append(segment)
        chapter.segments = merged
    return source


def _verify_custom_native_mapping(document: Document, plan: _Backfill) -> None:
    """Check an SDK reader claiming a native schema against the actual local template."""
    path = str(plan.template[0])
    source, target = document.source_lang, document.target_lang
    if plan.template_format == "html":
        options = _html_parse_options(document.meta, document.chapters)
        actual = read_html(path, source, target, **options)
    elif plan.template_format == "docx":
        actual = read_docx(path, source, target)
    elif plan.template_format == "epub":
        actual = read_epub(path, source, target)
        if plan.derived is not None:
            actual.fmt = "pdf"
            actual.meta[MINERU_EPUB_DIGEST] = plan.derived[1]
    else:
        # An external session cannot be recreated or inspected offline. The caller
        # must arrange for the declared session to still exist at render time.
        return
    if _source_layout(actual) != _source_layout(document):
        raise ValueError("Reader mapping does not match the native source template")


def _prepare_backfill(
    book: ParsedBook,
    document: Document,
    destination: Path,
    *,
    backfiller: BookBackfiller | None,
    mapping_format: str | None,
    format: str | None,
) -> _Backfill:
    schema = book.mapping_format
    if schema is None:
        raise ValueError(
            "This book has no backfill mapping; use render_book to create a new edition"
        )
    book._validate_backfill_identity()

    derived = _derived_path(book, document)
    native = _NATIVE_BACKFILL.get(schema)
    if native is not None:
        _check_native_mapping(schema, document, derived, native)

    mapping = None
    if backfiller is not None:
        if not callable(backfiller):
            raise TypeError("backfiller must be callable")
        if format is not None:
            raise ValueError("The custom backfiller, not format=, chooses the output format")
        if mapping_format is None or mapping_format != schema:
            raise ValueError(f"Custom backfill requires mapping_format={schema!r} for this book")
        if native is None:
            payload = book.mapping
            if payload is None:
                raise ValueError("Custom backfill requires a reader-owned mapping payload")
            mapping = _readonly_mapping(payload)
    else:
        if mapping_format is not None:
            raise ValueError("mapping_format= is only used with a custom backfiller")
        if native is None:
            raise ValueError(f"No native backfiller for {schema!r}; supply a compatible backfiller")
        if _native_format(destination, format) != native:
            raise ValueError(f"This mapping can only backfill a native {native} edition")

    _protect_destination(destination, book.source_path, derived)
    plan = _Backfill(
        (book.source_path, book.source_sha256),
        (derived, document.meta[MINERU_EPUB_DIGEST]) if derived is not None else None,
        native or ("epub" if derived is not None else document.fmt),
        mapping,
    )
    plan.verify_files()
    if native is not None and not book._native_reader:
        _verify_custom_native_mapping(document, plan)
    return plan


def check_backfill(
    book: ParsedBook,
    destination: str | Path,
    *,
    format: str | None = None,
    backfiller: BookBackfiller | None = None,
    mapping_format: str | None = None,
) -> None:
    """Check compatibility before running paid text steps.

    Does not invoke a writer, create an output, or check a remote BabelDOC session.
    Custom schemas are checked by exact identifier; their payload semantics belong to
    the paired reader/backfiller. A custom reader claiming a native HTML, EPUB or DOCX
    schema must reproduce the native source mapping. ``backfill_book`` repeats the
    checks before rendering, then verifies files again before publication.
    """
    _prepare_backfill(
        book,
        _backfill_document(book),
        Path(destination).absolute(),
        backfiller=backfiller,
        mapping_format=mapping_format,
        format=format,
    )


def _readonly_mapping(value: object) -> object:
    """Expose format-owned data without lending the callback any mutable objects."""
    if type(value) in (type(None), bool, int, float, str, bytes):
        return value
    if isinstance(value, Mapping):
        return MappingProxyType(
            {_readonly_mapping(key): _readonly_mapping(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_readonly_mapping(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_readonly_mapping(item) for item in value)
    raise TypeError("Backfill mappings must contain only plain data, not live Python objects")


def _details(meta: dict, *keys: str) -> Mapping[str, object]:
    return cast(
        Mapping[str, object], _readonly_mapping({key: meta[key] for key in keys if key in meta})
    )


def _native_mapping(
    document: Document, passages: tuple[Passage, ...], schema: str
) -> NativeBackfillMapping:
    segment_keys, document_keys = {
        "wenyi:epub@1": ((), ("epub_resources", "opf_path", "toc_paths", "toc_entries")),
        "wenyi:html@1": ((HTML_ATTRIBUTE_META_KEY,), ("html_parse", "chapter_tags")),
        "wenyi:docx@1": (
            ("table_id", "row", "col", "docx_grid_span", "docx_row_span", "list_num_id"),
            (),
        ),
        "wenyi:babeldoc@1": (
            ("babeldoc_id", "babeldoc_row", "page"),
            ("babeldoc_session_id", "babeldoc_pages"),
        ),
    }[schema]
    slots = []
    ids = iter(p.id for p in passages)
    for chapter in document.chapters:
        logical_index = -1
        head: Segment | None = None
        for segment in chapter.segments:
            if not segment.cont:
                logical_index += 1
                head = segment
            if not segment.source.strip():
                continue
            if head is None:
                raise ValueError(
                    "Native mapping begins with a continuation without a template slot"
                )
            slots.append(
                NativeBackfillSlot(
                    next(ids),
                    chapter.index,
                    segment.index,
                    logical_index,
                    segment.cont,
                    head.anchor,
                    head.resource_href or chapter.href,
                    head.kind,
                    _details(head.meta, *segment_keys),
                )
            )
    return NativeBackfillMapping(tuple(slots), _details(document.meta, *document_keys))


def _edition_snapshot(
    document: Document,
    passages: tuple[Passage, ...],
    *,
    bilingual: bool,
    order: _Order,
    preserve_source_style: bool,
    about_page: bool,
) -> EditionSnapshot:
    in_order = iter(passages)
    return EditionSnapshot(
        document.title,
        document.source_lang,
        document.target_lang,
        tuple(
            EditionChapter(
                chapter.index,
                chapter.title,
                tuple(islice(in_order, len(chapter.text_segments))),
            )
            for chapter in document.chapters
        ),
        bilingual,
        order,
        preserve_source_style,
        about_page,
    )


def _chapter_edition(document: Document) -> Document:
    """Project chapter text and outline, deliberately excluding format/template state."""
    chapters: list[Chapter] = []
    for chapter in document.chapters:
        segments: list[Segment] = []
        for segment in chapter.segments:
            meta = {
                key: segment.meta[key]
                for key in ("heading_level", HTML_ATTRIBUTE_META_KEY)
                if key in segment.meta
            }
            # The export view resolves known object transport tokens even when the new
            # edition has no copy of the underlying formula or other embedded object.
            if annotations := annotation_metadata(segment):
                meta[ANNOTATION_META_KEY] = annotations
            segments.append(
                Segment(
                    index=segment.index,
                    source=segment.source,
                    target=segment.target,
                    kind=segment.kind,
                    cont=segment.cont,
                    meta=meta,
                )
            )
        chapters.append(
            Chapter(
                index=chapter.index,
                title=chapter.title,
                segments=segments,
                meta={
                    key: chapter.meta[key]
                    for key in ("heading_level", "explicit_title")
                    if key in chapter.meta
                },
            )
        )
    return Document(
        title=document.title,
        source_lang=document.source_lang,
        target_lang=document.target_lang,
        fmt="txt",
        chapters=chapters,
    )


class _EditionStore(ExportSnapshotStore):
    """Bind the in-memory assembly snapshot to an explicitly authorized parser cache."""

    cache_dir: Path | None = None

    @property
    def source_dir(self) -> str:
        return str(self.cache_dir) if self.cache_dir is not None else super().source_dir


def _assemble_snapshot(
    document: Document,
    source_path: Path,
    output: Path,
    options: _NativeEdition,
    *,
    digest: str,
    cache_dir: Path | None = None,
    babeldoc_timeout: float = 600.0,
    language_pack: LanguagePack | None,
    source: str | None,
    target: str | None,
) -> None:
    plan = resolve_language_policy(
        PolicyContext(
            document.source_lang,
            document.target_lang,
            phase="export",
            format=options.format,
            backend="babeldoc" if options.format == "pdf" else "native",
            source_identity=digest,
            bilingual=options.bilingual,
            order=options.order,
            preserve_source_style=options.preserve_source_style,
            about_page=options.about_page,
        ),
        language_pack=language_pack,
        source=source,
        target=target,
    )
    snapshot = cast(
        _EditionStore, _EditionStore.from_parsed_document(str(output.parent), document, digest)
    )
    snapshot.cache_dir = cache_dir
    assemble(
        snapshot,
        str(source_path),
        str(output),
        options.format,
        bilingual=options.bilingual,
        order=options.order,
        preserve_source_style=options.preserve_source_style,
        about_page=options.about_page,
        babeldoc_timeout=babeldoc_timeout,
        language_policy=plan,
    )


def _publish_edition(
    destination: Path,
    render: Callable[[Path], None],
    verify: Callable[[], None],
) -> Path:
    # Do not disclose the final destination or its directory to callbacks. Copy the
    # single result into a sibling staging file for an atomic same-filesystem replace.
    with TemporaryDirectory(prefix="wenyi-edition-") as directory:
        output = Path(directory) / f"edition{destination.suffix}"
        render(output)
        try:
            info = output.lstat()
        except FileNotFoundError as error:
            raise ValueError("Edition writer did not create its authorized output file") from error
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Edition writer must create one private regular output file")
        with publish_target(destination) as temporary:
            shutil.copyfile(output, temporary)
            verify()
    return destination


def _validate_custom_options(
    format: str | None,
    language_pack: LanguagePack | None,
    source: str | None,
    target: str | None,
) -> None:
    if any(option is not None for option in (format, language_pack, source, target)):
        raise ValueError("A custom edition callback chooses its own format and language policy")


def render_book(
    book: ParsedBook | Document,
    destination: str | Path,
    *,
    format: str | None = None,
    writer: BookWriter | None = None,
    bilingual: bool = False,
    order: _Order = "target_first",
    preserve_source_style: bool = False,
    about_page: bool = True,
    language_pack: LanguagePack | None = None,
    source: str | None = None,
    target: str | None = None,
) -> Path:
    """Write a new TXT, Markdown, HTML, EPUB or DOCX edition from chapter text.

    The built-in writer reflows headings and paragraphs without reading the source or
    preserving its media, style, layout or package. The destination suffix selects the
    writer; optional ``format`` must agree. A supplied writer replaces native rendering.
    The callback is trusted Python code, not sandboxed. Only its private output file is
    published; its return value and any additional files are ignored.
    """
    _validate_order(order)
    destination = Path(destination).absolute()
    parsed = book if isinstance(book, ParsedBook) else None
    document = book.document if isinstance(book, ParsedBook) else book
    if parsed is None and MINERU_EPUB_DIGEST in document.meta:
        raise ValueError(
            "A MinerU document requires its ParsedBook to protect the derived EPUB template"
        )
    original = (
        parsed.source_path
        if parsed is not None
        else (Path(document.source_path).absolute() if document.source_path else None)
    )
    derived = _derived_path(parsed, document) if parsed is not None else None

    def verify() -> None:
        _protect_destination(destination, original, derived)

    verify()
    if writer is not None:
        if not callable(writer):
            raise TypeError("writer must be callable")
        _validate_custom_options(format, language_pack, source, target)
        edition = _edition_snapshot(
            document,
            parsed.passages() if parsed is not None else _document_passages(document),
            bilingual=bilingual,
            order=order,
            preserve_source_style=preserve_source_style,
            about_page=about_page,
        )
        return _publish_edition(destination, lambda output: writer(edition, output), verify)

    output_format = _native_format(destination, format)
    if output_format == "pdf":
        raise ValueError("Cannot generate a PDF edition; PDF backfill requires a BabelDOC mapping")
    edition_document = _chapter_edition(document)
    options = _NativeEdition(output_format, bilingual, order, preserve_source_style, about_page)
    return _publish_edition(
        destination,
        lambda output: _assemble_snapshot(
            edition_document,
            output.parent / "chapter-edition.txt",
            output,
            options,
            digest=parsed.source_sha256 if parsed is not None else "",
            language_pack=language_pack,
            source=source,
            target=target,
        ),
        verify,
    )


def backfill_book(
    book: ParsedBook,
    destination: str | Path,
    *,
    format: str | None = None,
    backfiller: BookBackfiller | None = None,
    mapping_format: str | None = None,
    bilingual: bool = False,
    order: _Order = "target_first",
    preserve_source_style: bool = False,
    about_page: bool = True,
    babeldoc_timeout: float = 600.0,
    language_pack: LanguagePack | None = None,
    source: str | None = None,
    target: str | None = None,
) -> Path:
    """Reuse the verified source (or derived EPUB) with a compatible backfill mapping.

    DOCX reconstructs supported structures, not an exact Word package. Native PDF
    backfill requires the original BabelDOC session and contacts the bridge. A custom
    backfiller sees only a read-only snapshot and private output path, and does not
    fall back to a built-in writer or a generated edition.
    """
    _validate_order(order)
    destination = Path(destination).absolute()
    document = _backfill_document(book)
    plan = _prepare_backfill(
        book,
        document,
        destination,
        backfiller=backfiller,
        mapping_format=mapping_format,
        format=format,
    )

    def verify() -> None:
        _protect_destination(destination, plan.source[0], plan.derived[0] if plan.derived else None)
        plan.verify_files()

    if backfiller is not None:
        _validate_custom_options(format, language_pack, source, target)
        assert mapping_format is not None  # Checked before reading the template.
        path, digest = plan.template
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Backfill template changed since parsing; restore it or parse again")
        passages = book.passages()
        mapping = (
            _native_mapping(document, passages, mapping_format)
            if mapping_format in _NATIVE_BACKFILL
            else plan.mapping
        )
        snapshot = BackfillSnapshot(
            _edition_snapshot(
                document,
                passages,
                bilingual=bilingual,
                order=order,
                preserve_source_style=preserve_source_style,
                about_page=about_page,
            ),
            mapping_format,
            mapping,
            data,
            plan.source[1],
            plan.template_format,
            digest,
        )
        return _publish_edition(destination, lambda output: backfiller(snapshot, output), verify)

    options = _NativeEdition(
        plan.template_format, bilingual, order, preserve_source_style, about_page
    )
    return _publish_edition(
        destination,
        lambda output: _assemble_snapshot(
            document,
            plan.source[0],
            output,
            options,
            digest=plan.source[1],
            cache_dir=book.cache_dir,
            babeldoc_timeout=babeldoc_timeout,
            language_pack=language_pack,
            source=source,
            target=target,
        ),
        verify,
    )

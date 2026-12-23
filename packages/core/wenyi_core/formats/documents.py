"""Read and write the document formats Wenyi already supports, as engine units.

This is a format like any other: ``read`` extracts ordered units, ``write`` puts their
translations back into a fresh parse of the original file. It exchanges nothing else with
the engine, so a workflow never depends on which format it is translating.
"""

from __future__ import annotations

import os
import re
from bisect import bisect_right
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import replace
from os import PathLike, fspath
from typing import Any

from ..files.source_hash import source_sha256
from ..i18n.languages import require_target_language
from ..models.contexts import OBJECT_RELATION, reference_source
from ..models.document import KIND_HEADING, Chapter, Document, Segment, uses_epub_template
from ..storage.run_store import ExportSnapshotStore
from ..text.alignment.objects import resolve_objects
from ..text.richtext import OBJECT_CHAR, Placeholder, RichText, Span
from ..text.ruby import strip_ruby_markers
from ..text.units import _EXTRA, Unit
from .assemble.writer import assemble
from .ingest.epub_reader import peek_epub_title
from .ingest.fb2_reader import peek_fb2_title
from .ingest.pdf_babeldoc import BABELDOC_ID_META, read_pdf_babeldoc_once
from .ingest.segmenter import load_document
from .markup.contracts import HTML_ATTRIBUTE_META_KEY
from .markup.objects import object_anchors
from .markup.placements import PlacementRecord
from .pdf_bridge import BabeldocBridgeError, BabeldocSessionLostError
from .pdf_bridge.settings import PdfBridge

_LITERAL = "literal"  # Key prefix of object characters that belong to the original text.
_CHARACTER = {"kind": "character"}
_OUTPUT_FORMATS = {
    ".docx": "docx",
    ".epub": "epub",
    ".htm": "html",
    ".html": "html",
    ".markdown": "markdown",
    ".md": "markdown",
    ".pdf": "pdf",
    ".txt": "txt",
}
# Formats without a title of their own in the file.
_NAMED_AFTER_FILE = {
    ".docx",
    ".htm",
    ".html",
    ".markdown",
    ".md",
    ".pdf",
    ".text",
    ".txt",
    ".xhtml",
}


def read(
    path: str | PathLike[str],
    *,
    cache: str | PathLike[str] | None = None,
    pdf: PdfBridge | None = None,
) -> list[Unit]:
    """Extract the translatable text of an EPUB, DOCX, HTML, FB2, PDF, Markdown or text file.

    Notes, formulas and images become placeholders; links and character styles become
    spans. Each chapter is one ``group``, headings have the role ``title``. ``meta`` tells
    you where a unit comes from: ``{"chapter": 0, "chapter_title": "One", "segment": 3}``.
    Table-of-contents and book titles that no heading repeats follow at the end, in the
    group ``titles``. The text of footnotes has the role ``note``.

    A PDF is first converted to an EPUB by the MinerU service, which reads its token from
    ``MINERU_API_KEY``. With ``pdf``, a bridge reads it instead and keeps its pages. Their units
    also have a ``page`` in ``meta``, counted from 1, and the name of their layout as ``role``,
    such as ``table_caption``, unless they are running text. ``cache`` names the folder that
    keeps the result, so that this is done only once. Other formats need neither.
    """
    document = _load(fspath(path), "auto", "zh", cache, pdf)
    registry = document.meta.get("epub_annotation_contexts")
    units = [unit for unit, _ in paragraph_units(document.chapters, registry)]
    headings = {_flat(_plain(unit.text)) for unit in units if unit.role == "title"}
    units += [
        Unit(title, {"title": title}, group="titles", role="title")
        for title in dict.fromkeys(_titles(document))
        if title not in headings
    ]
    return units


def write(
    units: Iterable[Unit],
    destination: str | PathLike[str],
    *,
    original: str | PathLike[str],
    target: str,
    source: str = "auto",
    bilingual: bool = False,
    source_first: bool = False,
    cache: str | PathLike[str] | None = None,
    pdf: PdfBridge | None = None,
) -> None:
    """Write ``units`` from :func:`read` into a copy of the original document.

    The destination's extension selects the format, which may differ from the original's:
    an EPUB keeps its layout as EPUB and is rebuilt for the others. A unit without a
    translation keeps its source text. An item still ``unresolved`` follows the format's
    own fallback: notes move to the end of the paragraph, styles are placed
    proportionally or dropped, and a formula or image is omitted with a logged warning.
    For a PDF original, pass the same ``cache`` and ``pdf`` as to ``read``. Only a PDF that was
    read with a bridge can be written as PDF. If the bridge has lost its layout, the file is
    read again.
    """
    out, path = fspath(destination), fspath(original)
    extension = os.path.splitext(out)[1].lower()
    if extension not in _OUTPUT_FORMATS:
        supported = ", ".join(sorted(_OUTPUT_FORMATS))
        raise ValueError(f"Cannot write {extension or 'a file without extension'}: use {supported}")
    if extension == ".pdf" and (pdf is None or not _is_pdf(path)):
        raise ValueError(
            "Cannot write .pdf: this needs the pages of a PDF original. Pass "
            "pdf=wenyi_core.PdfBridge() when you read it and when you write it"
        )
    if bilingual and source == "auto":
        raise ValueError("Bilingual output labels the original text; pass source, such as 'en'")
    target = require_target_language(target)
    units = list(units)
    run_dir = os.path.dirname(os.path.abspath(out)) if cache is None else fspath(cache)

    def publish(document: Document) -> None:
        titles = _fill(document, units)
        store = ExportSnapshotStore.from_parsed_document(run_dir, document, source_sha256(path))
        manifest = store.load_manifest()
        _fill_titles(manifest, titles)
        assemble(
            ExportSnapshotStore(
                run_dir, manifest, {chapter.index: chapter for chapter in document.chapters}
            ),
            path,
            out,
            _OUTPUT_FORMATS[extension],
            bilingual=bilingual,
            order="source_first" if source_first else "target_first",
            about_page=False,
            babeldoc_timeout=(pdf or PdfBridge()).timeout,
        )

    document = _load(path, source, target, cache, pdf)
    try:
        publish(document)
    except BabeldocSessionLostError:
        renewed = _load(path, source, target, cache, pdf, renew=True)
        if _paragraphs(renewed) != _paragraphs(document):
            raise BabeldocBridgeError(
                "The bridge had lost the layout of this PDF and now divides its text differently. "
                "Read the PDF again, for a project with engine.open, translate what is new, and "
                "then write it. Finished translations of unchanged paragraphs are kept."
            ) from None
        publish(renewed)


def book_title(path: str | PathLike[str]) -> str:
    """Return the title of a book without reading its chapters.

    EPUB and FB2 files name the book in their metadata; an EPUB without one, like every other
    format, is named after the file. The built-in workflow keeps a book's progress in a
    folder named after this title, so it finds the book again after the file is renamed.
    """
    name = fspath(path)
    extension = os.path.splitext(name)[1].lower()
    if extension == ".epub":
        return peek_epub_title(name)
    if extension == ".fb2":
        return peek_fb2_title(name)
    if extension in _NAMED_AFTER_FILE:
        return os.path.splitext(os.path.basename(name))[0]
    raise ValueError(
        f"Unsupported format: {extension} "
        "(supported: .epub / .txt / .md / .fb2 / .html / .xhtml / .pdf / .docx)"
    )


def _is_pdf(path: str) -> bool:
    return os.path.splitext(path)[1].lower() == ".pdf"


def _load(
    path: str,
    source: str,
    target: str,
    cache: str | PathLike[str] | None,
    pdf: PdfBridge | None,
    *,
    renew: bool = False,
) -> Document:
    if cache is None and _is_pdf(path):
        raise ValueError(
            "Reading a PDF is slow and needs a service. Pass cache='some folder' to read() and "
            "write(), so that it is done only once."
        )
    # The layout the writers expect below a run directory.
    folder = None if cache is None else os.path.join(fspath(cache), "source")
    if pdf is not None and folder is not None and _is_pdf(path):
        return read_pdf_babeldoc_once(
            path,
            source,
            target,
            bridge_url=pdf.url,
            pages=pdf.pages,
            cache_dir=folder,
            timeout=pdf.timeout,
            renew=renew,
        )
    # The engine splits oversized text itself, so a unit always is one whole paragraph.
    return load_document(path, source, target, cache_dir=folder)


def _paragraphs(document: Document) -> list[tuple[int, int, RichText]]:
    """Return what decides whether units of one parse fit into another."""
    return [
        (chapter.index, segment.index, _rich(segment, None))
        for chapter in document.chapters
        for segment in chapter.text_segments
    ]


def paragraph_units(
    chapters: Iterable[Chapter],
    registry: dict[str, Any] | None,
    *,
    known: Callable[[Chapter, tuple[Segment, ...]], Unit | None] | None = None,
) -> Iterator[tuple[Unit, tuple[Segment, ...]]]:
    """Describe every paragraph of a parsed document the way ``read`` returns it.

    A workflow may keep a long paragraph as slices: the first one and its continuations. Each
    unit is still the whole paragraph, with the position ``read`` gives it, and comes with the
    slices it was made of, so that one answer about it applies to all of them. Paragraphs
    without text are left out; those a workflow marked as left out are not, so that it can
    decide about them again. ``known`` may return the unit it already has for some slices.
    """
    loaded = list(chapters)
    notes = _note_anchors(loaded, registry)
    for chapter in loaded:
        segments = chapter.segments
        continuations = 0
        for position, first in enumerate(segments):
            if first.cont:
                continuations += 1
                continue
            end = position + 1
            while end < len(segments) and segments[end].cont:
                end += 1
            slices = tuple(segments[position:end])
            if known is not None and (unit := known(chapter, slices)) is not None:
                yield unit, slices
                continue
            whole = first
            if len(slices) > 1 or continuations:
                # The slices of one paragraph are numbered one by one; read counts paragraphs.
                whole = first.model_copy(
                    update={
                        "index": first.index - continuations,
                        "source": "".join(segment.source for segment in slices),
                    }
                )
            if whole.source.strip():
                yield _paragraph_unit(chapter, whole, registry, notes), slices


def _paragraph_unit(
    chapter: Chapter, segment: Segment, registry: dict[str, Any] | None, notes: Collection[str]
) -> Unit:
    """Describe one whole paragraph; ``notes`` are the paragraphs that are footnote text."""
    meta = {"chapter": chapter.index, "chapter_title": chapter.title, "segment": segment.index}
    if HTML_ATTRIBUTE_META_KEY in segment.meta:
        role = "attribute"  # Such as an image's alternative text: not prose, not context.
    elif segment.anchor in notes:
        role = "note"
    elif segment.kind == KIND_HEADING:
        role = "title"
    elif BABELDOC_ID_META in segment.meta:
        # Captions and page headers stand between the paragraphs of a page, but are not prose.
        label = str(segment.meta.get("layout_label") or "unknown")
        role = "body" if label == "plain text" else label.replace(" ", "_")
    else:
        role = "body"
    if BABELDOC_ID_META in segment.meta and isinstance(page := segment.meta.get("page"), int):
        meta["page"] = page + 1
    return Unit(
        _rich(segment, registry),
        meta,
        group=f"chapter {chapter.index}",
        role=role,
    )


def _note_anchors(chapters: Iterable[Chapter], registry: dict[str, Any] | None) -> set[str]:
    """Find the paragraphs that are the text of a footnote or endnote."""
    contexts = (registry or {}).get("contexts", {})
    return {
        anchor
        for chapter in chapters
        for segment in chapter.segments
        for item in _items(segment)
        if item.get("relation") == "noteref"
        for anchor in contexts.get(item.get("target_key"), {}).get("segment_anchors", ())
    }


def _items(segment: Segment) -> list[dict[str, Any]]:
    """Return the positioned items a format recorded, whichever of the two ways it uses."""
    return PlacementRecord(segment).items


def _rich(segment: Segment, registry: dict[str, Any] | None) -> RichText:
    """Describe a paragraph's source text with the items its format positioned in it."""
    items = _items(segment)
    points = sorted(
        (item for item in items if item["mode"] == "point"),
        key=lambda item: item["source_start"],
    )
    return _positioned(
        segment.source,
        [
            (
                item["source_start"],
                Placeholder(
                    _data(item),
                    reference_source(item, registry),
                    item["id"],
                    note=item.get("relation") != OBJECT_RELATION,
                ),
            )
            for item in points
        ],
        [
            Span(item["source_start"], item["source_end"], _data(item), item["id"])
            for item in items
            if item["mode"] == "range" and item["source_start"] < item["source_end"]
        ],
        # Only markup can print pronunciation above a word; elsewhere 〘〙 is punctuation.
        readings=segment.anchor is not None
        and strip_ruby_markers(segment.source) != segment.source,
    )


def _positioned(
    text: str,
    points: Sequence[tuple[int, Placeholder]],
    ranges: Iterable[Span],
    *,
    readings: bool = False,
) -> RichText:
    """Insert an object character at every ordered point and shift the ranges accordingly."""
    offsets = [offset for offset, _ in points]

    def shifted(span: Span) -> Span:
        start, end = span.start, span.end
        if start == 0 and end == len(text):
            last = end + len(offsets)  # A paragraph-wide link includes the images at its edges.
        else:
            start += sum(offset <= start for offset in offsets)
            last = end + sum(offset < end for offset in offsets)
        return replace(span, start=start, end=last)

    pieces = []
    start = 0
    for offset in offsets:
        pieces += [text[start:offset], OBJECT_CHAR]
        start = offset
    objects = [(offset + inserted, item) for inserted, (offset, item) in enumerate(points)]
    # Some files contain the object character itself; carry it along like any other object.
    objects += [
        (
            match.start() + sum(offset <= match.start() for offset in offsets),
            Placeholder(dict(_CHARACTER), "A symbol", f"{_LITERAL}{number}"),
        )
        for number, match in enumerate(re.finditer(OBJECT_CHAR, text))
    ]
    return RichText(
        "".join((*pieces, text[start:])),
        tuple(item for _, item in sorted(objects, key=lambda row: row[0])),
        tuple(map(shifted, ranges)),
        readings=readings,
    )


def saved_translation(
    slices: Sequence[Segment], source: RichText
) -> tuple[RichText, tuple[str, ...]]:
    """Rebuild a saved paragraph's translation, and the part of its text each slice holds.

    An item is placed where a marker still stands for it, or where it was aligned to exactly
    this text. The others stay unresolved, as nothing is known about them.
    """
    record = PlacementRecord(slices[0])
    saved = tuple(segment.target or "" for segment in slices)
    if not record.items and not any(OBJECT_CHAR in part for part in saved):
        return RichText("".join(saved)), saved  # Most paragraphs are only text.
    resolved = resolve_objects(
        saved,
        object_anchors(record.items),
        "".join(segment.source for segment in slices),
    )
    text = "".join(resolved.targets)
    rows = {row["id"]: row for row in record.positions(text)}
    for row in resolved.placements:
        if row["method"] != "unchanged_source" or row["id"] not in rows:
            rows[row["id"]] = row
    own = {item.key: item for item in source.items}
    points = []
    ranges: list[Span] = []
    for order, item in enumerate(record.items):
        row, known = rows.get(item["id"]), own.get(item["id"])
        if row is None or known is None:
            continue
        start, end = row["target_start"], row["target_end"]
        if isinstance(known, Placeholder):
            points.append((start, row.get("target_order", order), order, known))
        else:
            ranges.append(replace(known, start=start, end=end))
    nested: list[Span] = []
    ends: list[int] = []
    for span in sorted(ranges, key=lambda span: (span.start, -span.end)):
        while ends and ends[-1] <= span.start:
            ends.pop()
        if not ends or span.end <= ends[-1]:  # Overlapping ranges cannot be edited reliably.
            nested.append(span)
            ends.append(span.end)
    points.sort(key=lambda row: row[:3])
    target = _positioned(text, [(row[0], row[3]) for row in points], nested)
    target = replace(
        target,
        placeholders=tuple(
            # A symbol the source has not is an extra; it must not be taken for another object.
            item if item.key in own else replace(item, key=f"{_EXTRA}{item.key}")
            for item in target.placeholders
        ),
    )
    # An object between two slices belongs to the first one, as it does in a request.
    offsets = _flatten(target)[1]
    parts = []
    start = length = 0
    for part in resolved.targets:
        length += len(part)
        end = bisect_right(offsets, length) - 1
        parts.append(target.text[start:end])
        start = end
    return target, tuple(parts)


def _data(item: dict[str, Any]) -> dict[str, Any]:
    """Describe an item for code that filters or inspects units; writing only needs its key."""
    # Only a bridge names the kind itself: "formula", "link" or "style".
    kind = (
        item.get("kind")
        or item.get("object_tag")
        or item.get("html_tag")
        or item.get("relation")
        or "style"
    )
    data = {"kind": kind}
    if href := item.get("raw_href"):
        data["href"] = href
    return data


def _fill(document: Document, units: Iterable[Unit]) -> dict[str, str]:
    """Store translations in the parsed document and return the translated titles."""
    registry = document.meta.get("epub_annotation_contexts")
    segments = {
        (chapter.index, segment.index): (segment, _rich(segment, registry))
        for chapter in document.chapters
        for segment in chapter.text_segments
    }
    headings: dict[str, str] = {}
    titles: dict[str, str] = {}
    for unit in units:
        meta = unit.meta if isinstance(unit.meta, dict) else {}
        if "title" in meta:
            if unit.target is not None:
                titles[_flat(meta["title"])] = _plain(unit.target)
            continue
        position: Any = (meta.get("chapter"), meta.get("segment"))
        segment, source = segments.get(position, (None, None))
        if segment is None or source != unit.text:
            raise ValueError(
                f"The original document does not contain this unit: {unit.text.text[:60]!r}. "
                "Pass the file the units were read from, unchanged."
            )
        if unit.target is None:
            continue
        segment.target = _plain(unit.target)
        _place(segment, unit.target)
        if unit.role == "title":
            headings.setdefault(_flat(segment.source), segment.target)
    return titles | headings


def is_character(item: Placeholder) -> bool:
    """Tell an object character of the text itself from one that stands for something else."""
    return item.data == _CHARACTER


def _plain(text: RichText) -> str:
    return _flatten(text)[0]


def _flatten(text: RichText) -> tuple[str, list[int]]:
    """Return the text a document stores and, for every position, its offset in that text."""
    pieces = []
    offsets = [0]
    objects = iter(text.placeholders)
    for char in text.text:
        keep = char != OBJECT_CHAR or is_character(next(objects))
        pieces.append(char if keep else "")
        offsets.append(offsets[-1] + keep)
    return "".join(pieces), offsets


def item_offsets(target: RichText) -> list[tuple[str, int, int]]:
    """List every item with its offsets in the stored text: objects in order, then ranges."""
    offsets = _flatten(target)[1]
    objects = iter(target.placeholders)
    rows = [
        (next(objects).key, position, position)
        for position, char in enumerate(target.text)
        if char == OBJECT_CHAR
    ]
    rows += [(span.key, span.start, span.end) for span in target.spans]
    return [(key, offsets[start], offsets[end]) for key, start, end in rows]


def _place(segment: Segment, target: RichText) -> None:
    """Record positions in the translated text the way the writers expect them."""
    record = PlacementRecord(segment)
    if not record.items:
        return
    plain = _plain(target)
    points = {item.key for item in target.placeholders}
    known = {item["id"] for item in record.items}
    placements = tuple(
        {
            "id": key,
            "mode": "point" if key in points else "range",
            "target_start": start,
            "target_end": end,
            "target_order": order,
            "status": "aligned",
            "method": "engine",
        }
        for order, (key, start, end) in enumerate(item_offsets(target))
        if key in known
    )
    record.settle(segment.source, plain, placements)


def _flat(value: object) -> str:
    return " ".join(str(value or "").replace(OBJECT_CHAR, "").split())


def _titles(document: Document) -> Iterator[str]:
    """Yield every title shown outside the body text."""
    candidates = [chapter.title for chapter in document.chapters]
    if uses_epub_template(document.fmt, document.meta):
        candidates += [entry.get("title") for entry in document.meta.get("toc_entries", [])]
        candidates += [document.title, *document.meta.get("epub_subjects", [])]
    else:
        # Readers name untitled chapters after the file, which is not text to translate.
        candidates = [title for title in candidates if title != document.title]
    yield from filter(None, map(_flat, candidates))


def _fill_titles(manifest: dict[str, Any], titles: dict[str, str]) -> None:
    meta = manifest["meta"]
    for record in (*manifest["chapters"], *meta.get("toc_entries", [])):
        if translated := titles.get(_flat(record.get("title")), "").strip():
            record["title_translated"] = translated
    if manifest["fmt"] == "epub":
        if translated := titles.get(_flat(manifest["title"]), "").strip():
            meta["book_title_translated"] = translated
        if subjects := meta.get("epub_subjects"):
            meta["epub_subjects_translated"] = [
                titles.get(_flat(subject)) or subject for subject in subjects
            ]

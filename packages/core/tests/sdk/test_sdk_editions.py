from __future__ import annotations

from collections.abc import Mapping, MutableMapping
from dataclasses import FrozenInstanceError, replace
from io import BytesIO
from pathlib import Path
from typing import cast
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup
from docx import Document as WordDocument
from pypdf import PdfReader, PdfWriter
from wenyi_core.assemble import pdf_writer
from wenyi_core.assemble.epub_package import EpubChapter, EpubResource, EpubTocEntry, write_epub
from wenyi_core.config import Config, PipelineConfig
from wenyi_core.ingest import pdf_babeldoc
from wenyi_core.ingest.html_reader import read_html
from wenyi_core.ingest.pdf_reader import pdf_cache_epub_path
from wenyi_core.ingest.source_hash import source_sha256
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.sdk.documents import ParsedBook, ReadRequest, ReadResult, parse_book
from wenyi_core.sdk.editions import (
    BackfillSnapshot,
    EditionSnapshot,
    NativeBackfillMapping,
    backfill_book,
    check_backfill,
    render_book,
)

CONFIG = Config(source_lang="en", target_lang="zh")
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082"
)


def _translated(book: ParsedBook, drafts: dict[str, str]) -> ParsedBook:
    return book.with_passages(
        tuple(replace(p, target=drafts.get(p.source)) for p in book.passages())
    )


def _html(tmp_path: Path) -> Path:
    source = tmp_path / "original.html"
    source.write_text(
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        "<title>Table</title><style>.layout{display:grid}</style></head>"
        '<body><main class="layout"><h1>First chapter</h1>'
        '<p id="original">Repeated.</p><p id="second">Repeated.</p>'
        '<img src="figure.png"></main></body></html>',
        encoding="utf-8",
    )
    (tmp_path / "figure.png").write_bytes(PNG)
    return source


def _epub(destination: Path) -> None:
    write_epub(
        destination,
        title="Tides",
        lang="en",
        chapters=[
            EpubChapter(
                "tides.xhtml",
                "Tides",
                '<html xmlns="http://www.w3.org/1999/xhtml">'
                '<body><h1>Tides</h1><p id="caption">The sea.</p><img src="figure.png"/>'
                "</body></html>",
            )
        ],
        toc=[EpubTocEntry("tides.xhtml", "Tides")],
        resources=[EpubResource("figure.png", "image/png", PNG)],
    )


def test_html_native_backfill_and_generated_edition_are_distinct(tmp_path):
    source = _html(tmp_path)
    original = source.read_bytes()
    book = parse_book(source, CONFIG)
    assert book.mapping_format == "wenyi:html@1"
    filled = tmp_path / "native.html"
    check_backfill(book, filled)
    assert not filled.exists()

    book = _translated(book, {"First chapter": "首章", "Repeated.": "译文。"})
    assert backfill_book(book, filled, bilingual=True, order="source_first") == filled
    native = BeautifulSoup(filled.read_text(encoding="utf-8"), "html.parser")
    assert native.select_one("main.layout")
    style, heading, body, image = native.style, native.h1, native.body, native.img
    assert style is not None and ".layout{display:grid}" in style.text
    assert heading is not None and heading.text == "首章"
    assert body is not None
    body_text = body.get_text()
    assert body_text.index("Repeated.") < body_text.index("译文。")
    assert image is not None
    src = image["src"]
    assert isinstance(src, str) and src.startswith("data:image/png;base64,")
    assert source.read_bytes() == original

    source.unlink()  # A new edition depends on chapters, not the source template.
    generated = tmp_path / "generated.html"
    render_book(book, generated)
    reflow = BeautifulSoup(generated.read_text(encoding="utf-8"), "html.parser")
    heading = reflow.h1
    assert heading is not None and heading.text == "首章"
    assert [p.text for p in reflow.find_all("p")] == ["译文。", "译文。"]
    assert not reflow.find(["main", "img", "style"])


def test_backfill_rejects_layout_only_source_changes_and_input_aliases(tmp_path):
    source = _html(tmp_path)
    book = parse_book(source, CONFIG)
    with pytest.raises(ValueError, match="original source or derived template"):
        render_book(book, source)
    alias = tmp_path / "alias.html"
    try:
        alias.hardlink_to(source)
    except OSError:
        pytest.skip("Filesystem does not support hard links")
    with pytest.raises(ValueError, match="original source or derived template"):
        check_backfill(book, alias)

    filled = tmp_path / "filled.html"
    filled.write_bytes(b"already published")
    source.write_bytes(source.read_bytes().replace(b"display:grid", b"display:flex"))
    with pytest.raises(ValueError, match="Original source changed"):
        check_backfill(book, filled)
    with pytest.raises(ValueError, match="Original source changed"):
        backfill_book(book, filled)
    assert filled.read_bytes() == b"already published"


def test_preflight_rejects_incompatible_format_and_reordered_equal_segments(tmp_path):
    book = parse_book(_html(tmp_path), CONFIG)
    with pytest.raises(ValueError, match="only backfill a native html"):
        check_backfill(book, tmp_path / "native.epub")
    doc = book.document
    segments = next(c.segments for c in doc.chapters if len(c.segments) >= 2)
    assert segments[-2].source == segments[-1].source
    assert segments[-2].anchor != segments[-1].anchor
    segments[-2], segments[-1] = segments[-1], segments[-2]
    with pytest.raises(ValueError):
        check_backfill(replace(book, document=doc), tmp_path / "native.html")

    text = tmp_path / "source.txt"
    text.write_text("A paragraph.", encoding="utf-8")
    text_book = parse_book(text, CONFIG)
    with pytest.raises(ValueError, match="no backfill mapping"):
        check_backfill(text_book, tmp_path / "native.txt")


def test_builtin_reader_publishes_with_custom_replacement_using_native_slots(tmp_path):
    source = _html(tmp_path)
    book = parse_book(
        source,
        CONFIG,
        segmenter=lambda text: ("Repeat", "ed.") if text == "Repeated." else (text,),
    )
    book = _translated(book, {"Repeat": "第", "ed.": "一段。"})

    def fill(snapshot: BackfillSnapshot, output: Path) -> None:
        assert snapshot.template_format == "html"
        assert snapshot.template_sha256 == snapshot.source_sha256 == book.source_sha256
        assert isinstance(snapshot.mapping, NativeBackfillMapping)
        assert not hasattr(snapshot, "source_path")
        soup = BeautifulSoup(snapshot.template, "html.parser")
        paras = iter(soup.find_all("p"))
        slot_targets: dict[tuple[int, int], list[str]] = {}
        passages = {p.id: p for p in snapshot.edition.passages}
        for slot in snapshot.mapping.slots:
            passage = passages[slot.passage_id]
            if passage.source not in {"Repeat", "ed."}:
                continue
            assert slot.anchor
            assert passage.target is not None
            slot_targets.setdefault((slot.chapter_index, slot.logical_index), []).append(
                passage.target
            )
        assert list(slot_targets.values()) == [["第", "一段。"], ["第", "一段。"]]
        for targets in slot_targets.values():
            next(paras).string = "".join(targets)
        output.write_text(str(soup), encoding="utf-8")

    out = tmp_path / "filled.html"
    check_backfill(book, out, backfiller=fill, mapping_format="wenyi:html@1")
    backfill_book(book, out, backfiller=fill, mapping_format="wenyi:html@1")
    filled = BeautifulSoup(out.read_text(encoding="utf-8"), "html.parser")
    assert [p.text for p in filled.find_all("p")] == ["第一段。", "第一段。"]
    image = filled.img
    assert image is not None and image["src"] == "figure.png"


def test_custom_reader_can_supply_compatible_native_mapping(tmp_path):
    source = _html(tmp_path)

    def reader(request: ReadRequest) -> ReadResult:
        document = read_html(
            str(request.source_path),
            request.source_lang,
            request.target_lang,
            chapter_tags=frozenset({"h1", "h2", "h3"}),
        )
        return ReadResult(document, mapping_format="wenyi:html@1")

    book = parse_book(source, CONFIG, reader=reader)
    out = tmp_path / "native.html"
    check_backfill(book, out)
    backfill_book(_translated(book, {"Repeated.": "译文。"}), out)
    assert out.read_text(encoding="utf-8").count("译文。") == 2


@pytest.mark.parametrize(
    ("schema", "extension", "fmt"),
    [
        ("wenyi:html@1", ".html", "html"),
        ("wenyi:epub@1", ".epub", "epub"),
        ("wenyi:docx@1", ".docx", "docx"),
        ("wenyi:babeldoc@1", ".pdf", "pdf"),
    ],
)
def test_reader_claiming_native_mapping_must_match_actual_template(
    tmp_path, schema, extension, fmt
):
    source = tmp_path / f"original{extension}"
    if fmt == "docx":
        word = WordDocument()
        word.add_paragraph("Real Word source.")
        word.save(str(source))
    else:
        source.write_text("Not a native template.")

    def wrong(request: ReadRequest) -> ReadResult:
        return ReadResult(
            Document(
                fmt=fmt,
                source_lang=request.source_lang,
                target_lang=request.target_lang,
                chapters=[Chapter(index=0, segments=[Segment(index=0, source="Wrong source.")])],
            ),
            mapping_format=schema,
        )

    book = parse_book(source, CONFIG, reader=wrong)
    with pytest.raises(ValueError):
        check_backfill(book, tmp_path / f"native{extension}")


def test_generated_canonical_formats(tmp_path):
    book = Document(
        title="Paragraph edition",
        source_lang="en",
        target_lang="zh",
        fmt="custom",
        chapters=[
            Chapter(
                index=0,
                title="Chapter",
                segments=[
                    Segment(index=0, source="Chapter", target="第一章", kind="heading"),
                    Segment(index=1, source="Wave.", target="波浪。"),
                ],
            )
        ],
    )
    txt = tmp_path / "edition.txt"
    render_book(book, txt, bilingual=True, order="source_first")
    assert txt.read_text(encoding="utf-8").splitlines() == ["第一章", "", "Wave.", "", "波浪。"]
    md = tmp_path / "edition.md"
    render_book(book, md, format="markdown")
    assert md.read_text(encoding="utf-8").splitlines() == ["# 第一章", "", "波浪。"]
    epub = tmp_path / "edition.epub"
    render_book(book, epub, about_page=False)
    with ZipFile(epub) as archive:
        assert archive.read("mimetype") == b"application/epub+zip"
        body = archive.read("EPUB/ch0.xhtml").decode()
        assert "<h1>第一章</h1>" in body and "<p>波浪。</p>" in body
    docx = tmp_path / "edition.docx"
    render_book(book, docx)
    assert [p.text for p in WordDocument(str(docx)).paragraphs] == ["第一章", "波浪。"]
    with pytest.raises(ValueError, match="Cannot generate a PDF"):
        render_book(book, tmp_path / "edition.pdf")


@pytest.mark.parametrize("derived", [False, True])
def test_epub_backfill_keeps_package_media_and_mineru_checks_both_hashes(tmp_path, derived):
    original = tmp_path / ("original.pdf" if derived else "original.epub")
    cache = tmp_path / "explicit-cache" if derived else None
    template = original
    if derived:
        original.write_bytes(b"synthetic PDF identity; no conversion needed with cached EPUB")
        template = pdf_cache_epub_path(str(cache), source_sha256(original))
        template.parent.mkdir(parents=True)
    _epub(template)
    book = _translated(parse_book(original, CONFIG, cache_dir=cache), {"The sea.": "海洋。"})
    assert book.mapping_format == "wenyi:epub@1"
    out = tmp_path / "result.epub"
    check_backfill(book, out)
    backfill_book(book, out, about_page=False)
    with ZipFile(out) as archive:
        assert archive.read("EPUB/figure.png") == PNG
        body = archive.read("EPUB/tides.xhtml").decode()
        assert 'id="caption">海洋。' in body and 'src="figure.png"' in body
    with pytest.raises(ValueError, match="original source or derived template"):
        backfill_book(book, template)
    with pytest.raises(ValueError, match="original source or derived template"):
        render_book(book, template)
    published = out.read_bytes()
    if derived:
        template_hash = source_sha256(template)
        with pytest.raises(ValueError, match="MinerU.*ParsedBook"):
            render_book(book.document, template)
        assert source_sha256(template) == template_hash
        with pytest.raises(ValueError, match="only backfill a native epub"):
            check_backfill(book, tmp_path / "result.pdf")

        def custom(snapshot: BackfillSnapshot, output: Path) -> None:
            assert snapshot.template_format == "epub"
            assert snapshot.source_sha256 == source_sha256(original)
            assert snapshot.template_sha256 == source_sha256(template)
            assert snapshot.source_sha256 != snapshot.template_sha256
            assert isinstance(snapshot.mapping, NativeBackfillMapping)
            passage = next(p for p in snapshot.edition.passages if p.source == "The sea.")
            slot = next(s for s in snapshot.mapping.slots if s.passage_id == passage.id)
            assert slot.resource_href is not None and slot.resource_href.endswith("tides.xhtml")
            with ZipFile(BytesIO(snapshot.template)) as archive:
                output.write_bytes(archive.read("EPUB/figure.png"))

        custom_output = tmp_path / "custom.png"
        backfill_book(book, custom_output, backfiller=custom, mapping_format="wenyi:epub@1")
        assert custom_output.read_bytes() == PNG
        original.write_bytes(b"changed PDF")
        with pytest.raises(ValueError, match="Original source changed"):
            backfill_book(book, out)
        original.write_bytes(b"synthetic PDF identity; no conversion needed with cached EPUB")
        template.unlink()
        with pytest.raises(ValueError, match="Derived EPUB template is missing"):
            check_backfill(book, out)
    assert out.read_bytes() == published


def test_docx_backfill_reconstructs_table_and_copies_media(tmp_path):
    original = tmp_path / "original.docx"
    word = WordDocument()
    word.add_heading("Tides", 1)
    word.add_paragraph().add_run("The sea.").bold = True
    word.add_table(1, 1).cell(0, 0).text = "Foam."
    word.add_picture(BytesIO(PNG))
    word.save(str(original))
    book = _translated(parse_book(original, CONFIG), {"The sea.": "海洋。", "Foam.": "泡沫。"})
    out = tmp_path / "filled.docx"
    check_backfill(book, out)
    backfill_book(book, out)
    translated = WordDocument(str(out))
    assert translated.tables[0].cell(0, 0).text == "泡沫。"
    assert next(p for p in translated.paragraphs if p.text == "海洋。").runs[0].bold
    assert len(translated.inline_shapes) == 1

    generated = tmp_path / "chapter.docx"
    render_book(book, generated)
    rebuilt = WordDocument(str(generated))
    assert not rebuilt.tables and not rebuilt.inline_shapes
    assert "泡沫。" in [p.text for p in rebuilt.paragraphs]


def test_babeldoc_preflight_is_offline_and_native_backfill_uses_saved_session(
    tmp_path, monkeypatch
):
    source = tmp_path / "source.pdf"
    original = PdfWriter()
    original.add_blank_page(width=100, height=100)
    original.write(source)
    bridge_calls = []

    class Inspection:
        def __init__(self, _path):
            pass

        def is_image_only(self, _pages):
            return False

        def chapter_starts(self):
            return []

    class Bridge:
        def __init__(self, url, *, timeout):
            assert url == "http://bridge.example"

        def extract(self, _path, *, pages):
            bridge_calls.append("extract")
            assert pages is None
            return {
                "session_id": "sdk-test",
                "paragraphs": {"paragraphs": [{"id": "0:0", "source": "The sea.", "page": 0}]},
            }

        def fillback(self, session_id, mapping, *, out_path, **_options):
            bridge_calls.append("fillback")
            assert (session_id, mapping) == ("sdk-test", {"0:0": "海洋。"})
            result = PdfWriter()
            result.add_blank_page(width=200, height=200)
            result.add_metadata({"/Title": mapping["0:0"]})
            result.write(out_path)
            return out_path

    monkeypatch.setattr(pdf_babeldoc, "_PdfInspection", Inspection)
    monkeypatch.setattr(pdf_babeldoc, "BabeldocBridgeClient", Bridge)
    monkeypatch.setattr(pdf_writer, "BabeldocBridgeClient", Bridge)
    config = Config(
        source_lang="en",
        target_lang="zh",
        pipeline=PipelineConfig(
            pdf_backend="babeldoc", babeldoc_bridge_url="http://bridge.example"
        ),
    )
    book = parse_book(source, config, cache_dir=tmp_path / "cache")
    assert book.mapping_format == "wenyi:babeldoc@1"
    out = tmp_path / "filled.pdf"
    check_backfill(book, out)
    assert bridge_calls == ["extract"] and not out.exists()
    backfill_book(_translated(book, {"The sea.": "海洋。"}), out)
    assert bridge_calls == ["extract", "fillback"]
    metadata = PdfReader(out).metadata
    assert metadata is not None and metadata.title == "海洋。"


def _xml_reader(request: ReadRequest) -> ReadResult:
    root = ET.parse(request.source_path).getroot()
    return ReadResult(
        Document(
            title=root.tag,
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            fmt="xml",
            chapters=[
                Chapter(
                    index=0,
                    segments=[Segment(index=i, source=p.text or "") for i, p in enumerate(root)],
                )
            ],
        ),
        mapping_format="example:xml@1",
        mapping={"locators": [node.attrib["id"] for node in root]},
    )


def test_custom_backfill_is_paired_and_preserves_distinct_equal_passages(tmp_path):
    source = tmp_path / "original.xml"
    source.write_text('<body><p id="a">Same.</p><p id="b">Same.</p></body>', encoding="utf-8")
    book = parse_book(source, CONFIG, reader=_xml_reader)
    result = tmp_path / "translated.xml"
    first, second = book.passages()
    selected = book.with_passages((replace(first, target="甲。"), replace(second, target="乙。")))
    calls = []

    def write(snapshot: BackfillSnapshot, output: Path) -> None:
        calls.append(output)
        assert snapshot.edition.passages == selected.passages()
        mapping = snapshot.mapping
        assert isinstance(mapping, Mapping) and mapping == {"locators": ("a", "b")}
        assert snapshot.template == source.read_bytes()
        mutable = cast(MutableMapping[str, object], mapping)
        with pytest.raises(TypeError):
            mutable["locators"] = []
        root = ET.fromstring(snapshot.template)
        by_id = {node.attrib["id"]: node for node in root}
        locators = mapping["locators"]
        assert isinstance(locators, tuple)
        for locator, passage in zip(locators, snapshot.edition.passages, strict=True):
            by_id[locator].text = passage.target
        ET.ElementTree(root).write(output, encoding="utf-8")

    with pytest.raises(ValueError, match="No native backfiller"):
        check_backfill(book, result)
    with pytest.raises(ValueError, match="requires mapping_format"):
        check_backfill(book, result, backfiller=write)
    with pytest.raises(ValueError, match="requires mapping_format"):
        check_backfill(book, result, backfiller=write, mapping_format="example:xml@2")
    check_backfill(book, result, backfiller=write, mapping_format="example:xml@1")
    assert not calls and not result.exists()
    backfill_book(selected, result, backfiller=write, mapping_format="example:xml@1")
    assert [(p.attrib["id"], p.text) for p in ET.parse(result).getroot()] == [
        ("a", "甲。"),
        ("b", "乙。"),
    ]
    assert len(calls) == 1 and not calls[0].parent.exists()

    other_source = tmp_path / "other.xml"
    other_source.write_text(source.read_text().replace('id="a"', 'id="c"'), encoding="utf-8")
    other_book = parse_book(other_source, CONFIG, reader=_xml_reader)
    with pytest.raises(ValueError):
        misplaced = replace(
            book, source_path=other_book.source_path, source_sha256=other_book.source_sha256
        )
        check_backfill(misplaced, result, backfiller=write, mapping_format="example:xml@1")


def test_private_writer_publication_has_no_fallback_or_sidecars(tmp_path):
    book = parse_book(_html(tmp_path), CONFIG)
    destination = tmp_path / "output" / "custom.csv"
    destination.parent.mkdir()
    destination.write_bytes(b"previous")
    stages = []

    def writer(snapshot: EditionSnapshot, output: Path) -> None:
        stages.append(output)
        assert snapshot.passages == book.passages()
        assert not hasattr(snapshot, "source_path") and not hasattr(snapshot, "cache_dir")
        with pytest.raises(FrozenInstanceError):
            setattr(snapshot.chapters[0].passages[0], "target", "unexpected edit")
        assert destination.parent not in output.parents
        assert destination.read_bytes() == b"previous"
        output.write_bytes(b"result")
        output.with_suffix(".log").write_bytes(b"private sidecar")

    def broken(snapshot: EditionSnapshot, output: Path) -> None:
        writer(snapshot, output)
        raise RuntimeError("writer failed after writing")

    with pytest.raises(RuntimeError, match="writer failed after writing"):
        render_book(book, destination, writer=broken)
    assert destination.read_bytes() == b"previous"
    assert not stages[0].parent.exists()
    assert render_book(book, destination, writer=writer) == destination
    assert destination.read_bytes() == b"result"
    assert list(destination.parent.iterdir()) == [destination]
    assert len(stages) == 2 and not stages[1].parent.exists()
    with pytest.raises(ValueError, match="did not create"):
        render_book(book, destination, writer=lambda *_: None)
    assert destination.read_bytes() == b"result"


def test_backfill_checks_source_again_after_callback_before_publication(tmp_path):
    source = tmp_path / "original.xml"
    source.write_text('<body><p id="a">Original.</p></body>', encoding="utf-8")
    book = parse_book(source, CONFIG, reader=_xml_reader)
    destination = tmp_path / "filled.xml"
    destination.write_bytes(b"previous")

    def stale(snapshot: BackfillSnapshot, output: Path) -> None:
        output.write_bytes(snapshot.template)
        source.write_text("<body/>", encoding="utf-8")

    with pytest.raises(ValueError, match="Original source changed"):
        backfill_book(book, destination, backfiller=stale, mapping_format="example:xml@1")
    assert destination.read_bytes() == b"previous"

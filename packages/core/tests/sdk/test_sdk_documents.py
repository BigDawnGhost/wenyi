"""Offline contract tests for the SDK's rich document input bridge."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest
from docx import Document as WordDocument
from pypdf import PdfWriter
from wenyi_core.config import Config, PipelineConfig, SegmentConfig
from wenyi_core.ingest import pdf_babeldoc, pdf_reader
from wenyi_core.ingest.source_hash import source_sha256
from wenyi_core.models.document import MINERU_EPUB_DIGEST, Chapter, Document, Segment
from wenyi_core.sdk.documents import ReadRequest, ReadResult, parse_book
from wenyi_core.sdk.steps import apply_step

from tests.sample_data import write_sample_epub

_DUPLICATE_XML = '<items><p id="a">Same.</p><p id="b">Same.</p></items>'


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        source_lang="en",
        target_lang="zh",
        segment=SegmentConfig(max_tokens_per_segment=0),
        state_dir=str(tmp_path / "unopened-state"),
    )


def _read_xml(request: ReadRequest) -> ReadResult:
    root = ElementTree.parse(request.source_path).getroot()
    segments = [
        Segment(
            index=12 + index * 5,
            source=node.text or "",
            anchor=node.attrib["id"],
            meta={"detail": ["preserve"]},
        )
        for index, node in enumerate(root)
    ]
    return ReadResult(
        Document(
            fmt="xml",
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            chapters=[
                Chapter(index=3, href="items.xml", template=_DUPLICATE_XML, segments=segments)
            ],
            meta={"author": "Fixture"},
        ),
        mapping_format="example:xml@1",
        mapping={segment.index: segment.anchor for segment in segments},
    )


def test_custom_reader_projection_and_merge_use_identity(tmp_path: Path, config: Config):
    source = tmp_path / "items.xml"
    source.write_text(_DUPLICATE_XML, encoding="utf-8")
    cache = tmp_path / "custom-cache"
    requests = []

    def read(request):
        requests.append(request)
        result = _read_xml(request)
        result.document.chapters[0].segments[0].target_before_polish = "Prior draft."
        return result

    book = parse_book(source, config, reader=read, cache_dir=cache)
    assert requests == [ReadRequest(source, source_sha256(source), "en", "zh", cache)]
    assert book.source_path == source
    assert book.source_sha256 == source_sha256(source)
    assert book.document.source_path == str(source)
    assert book.cache_dir == cache
    assert book.mapping_format == "example:xml@1"
    assert book.mapping == {12: "a", 17: "b"}
    assert not book._native_reader

    first, second = batch = book.passages()
    assert first.source == second.source == "Same."
    assert first.id != second.id
    assert parse_book(source, config, reader=_read_xml).passages() == batch
    edited = apply_step(batch, lambda rows: {rows[0].id: "第二个。"}, only=second.id)
    revised = book.with_passages(reversed(edited))
    assert revised.passages() == edited
    assert book.passages() == batch
    assert revised.mapping == book.mapping
    assert revised.document.meta == book.document.meta
    assert revised.document.chapters[0].template == book.document.chapters[0].template
    assert [segment.index for segment in revised.document.chapters[0].segments] == [12, 17]
    assert revised.document.chapters[0].segments[0].target_before_polish == "Prior draft."
    assert [segment.meta for segment in revised.document.chapters[0].segments] == [
        {"detail": ["preserve"]},
        {"detail": ["preserve"]},
    ]
    blanked = revised.with_passages([replace(first, target="")])
    assert [p.target for p in blanked.passages()] == ["", "第二个。"]
    restored = blanked.with_passages([first])
    assert [p.target for p in restored.passages()] == [None, "第二个。"]
    assert not cache.exists()
    assert not Path(config.state_dir).exists()


def test_rejects_foreign_duplicate_and_changed_source(tmp_path: Path, config: Config):
    source = tmp_path / "items.xml"
    other_source = tmp_path / "other.xml"
    for path in (source, other_source):
        path.write_text(_DUPLICATE_XML, encoding="utf-8")
    book = parse_book(source, config, reader=_read_xml)
    other_book = parse_book(other_source, config, reader=_read_xml)
    first, second = book.passages()

    with pytest.raises(ValueError, match="Foreign passage"):
        book.with_passages([replace(first, target="ignored"), other_book.passages()[0]])
    with pytest.raises(ValueError, match="Duplicate passage"):
        book.with_passages([first, first])
    with pytest.raises(ValueError, match="Source text changed"):
        book.with_passages([first, replace(second, source="Else.")])
    assert [p.target for p in book.passages()] == [None, None]


def test_reader_document_and_mapping_are_detached_and_identity_is_sealed(
    tmp_path: Path, config: Config
):
    source = tmp_path / "items.xml"
    source.write_text(_DUPLICATE_XML, encoding="utf-8")
    read_result = _read_xml(ReadRequest(source, source_sha256(source), "en", "zh"))
    retained_mapping = {12: ["a"], 17: ["b"]}
    read_result = replace(read_result, mapping=retained_mapping)
    book = parse_book(source, config, reader=lambda _: read_result)
    read_result.document.chapters[0].segments.reverse()
    retained_mapping[12][0] = "b"
    external_copy = book.mapping
    assert isinstance(external_copy, dict)
    external_copy[17].append("a")
    assert book.mapping == {12: ["a"], 17: ["b"]}
    assert book.document.chapters[0].segments[0].index == 12

    revised = book.with_passages([replace(book.passages()[0], target="第一个。")])
    revised._validate_backfill_identity()
    foreign = replace(revised, document=read_result.document)
    with pytest.raises(ValueError, match="source identity changed"):
        foreign._validate_backfill_identity()
    revised.document.chapters[0].segments[0].anchor = "b"
    with pytest.raises(ValueError, match="source identity changed"):
        revised._validate_backfill_identity()
    book._validate_backfill_identity()
    revised = book.with_passages([replace(book.passages()[0], target="第一个。")])
    revised.document.chapters[0].template = "<unrelated />"
    with pytest.raises(ValueError, match="source identity changed"):
        revised._validate_backfill_identity()


@pytest.mark.parametrize("foreign_mapping", [{12: "b", 17: "a"}, {17: "b", 12: "a"}])
def test_same_file_with_a_different_custom_map_cannot_cross_bind(
    tmp_path: Path, config: Config, foreign_mapping: dict[int, str]
):
    source = tmp_path / "items.xml"
    source.write_text(_DUPLICATE_XML, encoding="utf-8")
    book = parse_book(source, config, reader=_read_xml)
    foreign_book = parse_book(
        source,
        config,
        reader=lambda request: replace(_read_xml(request), mapping=foreign_mapping),
    )
    assert book.document == foreign_book.document
    assert book.source_sha256 == foreign_book.source_sha256
    with pytest.raises(ValueError, match="Foreign passage"):
        book.with_passages(foreign_book.passages())


def test_source_annotations_are_sealed_but_target_placements_are_not(
    tmp_path: Path, config: Config
):
    source = tmp_path / "items.xml"
    source.write_text(_DUPLICATE_XML, encoding="utf-8")

    def read(request: ReadRequest) -> ReadResult:
        result = _read_xml(request)
        result.document.meta["toc_entries"] = [{"title": "Items", "node_index": 0}]
        result.document.chapters[0].segments[0].meta["epub_annotations"] = {
            "items": [{"id": "inline", "source_start": 0, "source_end": 4}]
        }
        return result

    book = parse_book(source, config, reader=read)
    revised = book.with_passages([replace(book.passages()[0], target="一样。")])
    revised.document.meta["toc_entries"][0]["title_translated"] = "项目"
    annotations = revised.document.chapters[0].segments[0].meta["epub_annotations"]
    annotations["target_digest"] = "candidate"
    annotations["placements"] = [{"id": "inline", "target_start": 0, "target_end": 2}]
    revised._validate_backfill_identity()
    annotations["items"][0]["source_start"] += 1
    with pytest.raises(ValueError, match="source identity changed"):
        revised._validate_backfill_identity()


def test_reader_index_collisions_and_invalid_result_fail(tmp_path: Path, config: Config):
    source = tmp_path / "items.xml"
    source.write_text(_DUPLICATE_XML, encoding="utf-8")

    def duplicate_indices(request):
        result = _read_xml(request)
        result.document.chapters[0].segments[1].index = 12
        return result

    with pytest.raises(ValueError, match="Duplicate segment index"):
        parse_book(source, config, reader=duplicate_indices)
    with pytest.raises(TypeError, match="reader must return a ReadResult"):
        parse_book(
            source, config, reader=lambda request: cast(ReadResult, _read_xml(request).document)
        )


@pytest.mark.parametrize("mutate_in", ["reader", "segmenter"])
def test_source_is_verified_through_reader_and_segmenter(
    tmp_path: Path, config: Config, mutate_in: str
):
    source = tmp_path / "items.xml"
    source.write_text(_DUPLICATE_XML, encoding="utf-8")

    def reader(request):
        result = _read_xml(request)
        if mutate_in == "reader":
            source.write_text("replaced", encoding="utf-8")
        return result

    def segmenter(text):
        if mutate_in == "segmenter":
            source.write_text("replaced", encoding="utf-8")
        return (text,)

    with pytest.raises(ValueError, match="Source changed during parsing"):
        parse_book(source, config, reader=reader, segmenter=segmenter)


@pytest.mark.parametrize(
    ("filename", "content", "fmt", "mapping_format"),
    [
        ("book.txt", "Hello.", "text", None),
        ("book.md", "# Chapter\n\nHello.", "text", None),
        (
            "book.fb2",
            '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
            "<body><section><p>Hello.</p></section></body></FictionBook>",
            "fb2",
            None,
        ),
        ("book.xhtml", "<html><body><p>Hello.</p></body></html>", "html", "wenyi:html@1"),
    ],
)
def test_builtin_reader_capabilities(
    tmp_path: Path,
    config: Config,
    filename: str,
    content: str,
    fmt: str,
    mapping_format: str | None,
):
    source = tmp_path / filename
    source.write_text(content, encoding="utf-8")
    book = parse_book(source, config)
    assert book.document.fmt == fmt
    assert book.mapping_format == mapping_format
    assert book.mapping is None and book.cache_dir is None
    assert [passage.source for passage in book.passages()][-1] == "Hello."
    assert not Path(config.state_dir).exists()


def test_builtin_docx_preserves_style_metadata(tmp_path: Path, config: Config):
    source = tmp_path / "book.docx"
    word = WordDocument()
    word.add_paragraph().add_run("Bold.").bold = True
    word.add_table(rows=1, cols=1).cell(0, 0).text = "Cell."
    word.save(str(source))
    book = parse_book(source, config)
    assert book.mapping_format == "wenyi:docx@1"
    assert book.mapping is None
    revised = book.with_passages([replace(book.passages()[0], target="粗体。")])
    assert book._native_reader and revised._native_reader
    assert revised.document.chapters[0].segments[0].meta["docx_style"]["bold"] is True
    cell = next(seg for seg in revised.document.chapters[0].segments if seg.source == "Cell.")
    assert cell.meta["col"] == 0
    cell.meta["col"] = 1
    with pytest.raises(ValueError, match="source identity changed"):
        revised._validate_backfill_identity()


def test_custom_split_keeps_anchor_and_reader_indices(tmp_path: Path, config: Config):
    source = tmp_path / "book.html"
    source.write_text(
        "<html><body><p><em>First.</em> Second.</p><p>Other.</p></body></html>",
        encoding="utf-8",
    )
    baseline = parse_book(source, config)

    def split(text):
        head, sep, tail = text.partition(". ")
        return (head + sep, tail) if sep else (text,)

    split_book = parse_book(source, config, segmenter=split)
    original, untouched = baseline.document.chapters[0].segments
    first, continuation, other = split_book.document.chapters[0].segments
    assert split_book.mapping_format == "wenyi:html@1"
    assert first.source + continuation.source == original.source
    assert first.anchor == original.anchor
    assert first.meta == original.meta
    assert first.index == original.index
    assert continuation.anchor is None and continuation.cont
    assert continuation.resource_href == first.resource_href
    assert continuation.index not in {first.index, other.index}
    assert other == untouched
    assert [p.source for p in split_book.passages()] == ["First. ", "Second.", "Other."]
    with pytest.raises(ValueError, match="Foreign passage"):
        split_book.with_passages(baseline.passages())


def test_default_builtin_split_respects_budget(tmp_path: Path, config: Config, monkeypatch):
    source = tmp_path / "book.txt"
    source.write_text("First. Second.", encoding="utf-8")
    monkeypatch.setattr("wenyi_core.ingest.segmenter.count_tokens", len)
    config.segment.max_tokens_per_segment = 8
    book = parse_book(source, config)
    assert [p.source for p in book.passages()] == ["First.", " Second."]
    assert book.document.chapters[0].segments[1].cont


@pytest.mark.parametrize("slices", [(), ("first",), ("", "First."), ("First", ". ")])
def test_custom_split_rejects_non_lossless_slices(tmp_path: Path, config: Config, slices):
    source = tmp_path / "book.txt"
    source.write_text("First.", encoding="utf-8")
    with pytest.raises(ValueError, match="reconstruct the source"):
        parse_book(source, config, segmenter=lambda _: slices)


def test_custom_split_rejects_splitting_a_saved_draft(tmp_path: Path, config: Config):
    source = tmp_path / "items.xml"
    source.write_text(_DUPLICATE_XML, encoding="utf-8")

    def reader(request):
        result = _read_xml(request)
        result.document.chapters[0].segments[0].target = ""
        return result

    with pytest.raises(ValueError, match="existing target"):
        parse_book(source, config, reader=reader, segmenter=lambda text: (text[:2], text[2:]))


def test_mineru_reuses_explicit_cache_and_binds_derived_epub(
    tmp_path: Path, config: Config, monkeypatch
):
    source = tmp_path / "book.pdf"
    source.write_bytes(b"Original bytes used as identity only")
    cache = tmp_path / "explicit-cache"
    epub = cache / source_sha256(source) / "converted.epub"
    epub.parent.mkdir(parents=True)
    write_sample_epub(str(epub))
    service = Mock(side_effect=AssertionError("Offline parse tried to use a service"))
    monkeypatch.setattr(pdf_reader, "convert_pdf_to_epub", service)
    with pytest.raises(ValueError, match="explicit cache_dir"):
        parse_book(source, config)

    parsed = parse_book(source, config, cache_dir=cache, mineru_token_resolver=service)
    direct_epub = parse_book(epub, config)
    assert parsed.document.fmt == "pdf"
    assert parsed.mapping_format == direct_epub.mapping_format == "wenyi:epub@1"
    assert parsed.document.meta[MINERU_EPUB_DIGEST] == source_sha256(epub)
    assert parsed.source_sha256 == source_sha256(source)
    assert parsed.cache_dir == cache
    assert [p.source for p in parsed.passages()] == [p.source for p in direct_epub.passages()]
    assert parsed.passages()[0].id != direct_epub.passages()[0].id
    revised = parsed.with_passages([replace(parsed.passages()[0], target="译文")])
    revised._validate_backfill_identity()
    assert revised.document.meta[MINERU_EPUB_DIGEST] == source_sha256(epub)
    revised.document.meta["epub_resources"][0]["href"] = "wrong.xhtml"
    with pytest.raises(ValueError, match="source identity changed"):
        revised._validate_backfill_identity()
    assert not Path(config.state_dir).exists()
    service.assert_not_called()


def test_babeldoc_explicit_config_preserves_session_and_disallows_splitting(
    tmp_path: Path, config: Config, monkeypatch
):
    source = tmp_path / "book.pdf"
    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=100)
    pdf.write(source)
    cache = tmp_path / "explicit-cache"
    config.pipeline = PipelineConfig(
        pdf_backend="babeldoc",
        babeldoc_bridge_url="http://example.invalid",
        babeldoc_pages="1",
        babeldoc_timeout=5,
    )
    config.segment.max_tokens_per_segment = 1
    bridge = Mock()
    bridge.return_value.extract.return_value = {
        "session_id": "offline-session",
        "paragraphs": {"paragraphs": [{"id": "layout-1", "source": "Hello world."}]},
    }
    monkeypatch.setattr(pdf_babeldoc, "BabeldocBridgeClient", bridge)

    with pytest.raises(ValueError, match="layout-bound BabelDOC"):
        parse_book(source, config, cache_dir=cache, segmenter=lambda text: (text,))
    bridge.assert_not_called()
    assert not cache.exists()

    book = parse_book(source, config, cache_dir=cache)
    bridge.assert_called_once_with("http://example.invalid", timeout=5)
    bridge.return_value.extract.assert_called_once_with(str(source), pages="1")
    assert book.mapping_format == "wenyi:babeldoc@1"
    assert book.document.meta["babeldoc_session_id"] == "offline-session"
    assert book.passages()[0].source == "Hello world."
    revised = book.with_passages([replace(book.passages()[0], target="你好。")])
    assert revised.document.chapters[0].segments[0].meta["babeldoc_id"] == "layout-1"
    assert (cache / "babeldoc_extract.json").is_file()
    assert not Path(config.state_dir).exists()

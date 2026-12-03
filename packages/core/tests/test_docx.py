"""DOCX ingestion, assembly and default CLI output-format tests."""

from __future__ import annotations

import io
import os
import struct
import tempfile
import unittest
import zipfile
import zlib
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree

from docx import Document as DocxDocument
from docx.shared import RGBColor
from typer.testing import CliRunner
from wenyi_cli.cli import app
from wenyi_cli.commands.validation import resolve_output_format
from wenyi_core.config import Config
from wenyi_core.formats.assemble.docx_writer import _assemble_docx
from wenyi_core.formats.assemble.writer import assemble
from wenyi_core.formats.ingest.docx_reader import read_docx, read_docx_media
from wenyi_core.formats.ingest.segmenter import load_document
from wenyi_core.formats.markup.docx_styles import merge_align_results, proportional_range_placements
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.document import KIND_HEADING, KIND_TEXT
from wenyi_core.storage.file import FileStorage
from wenyi_core.storage.run_store import STATUS_DONE


def _write_sample_docx(path: str) -> None:
    doc = DocxDocument()
    doc.add_heading("Chapter One", level=1)
    doc.add_paragraph("Hello world.")
    doc.add_heading("Section", level=2)
    doc.add_paragraph("More text.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "A"
    table.cell(0, 1).text = "B"
    table.cell(1, 0).text = "C"
    table.cell(1, 1).text = "D"
    doc.save(path)


def _strip_numbering_part(src_path: str, dest_path: str) -> None:
    """Create a valid package without the optional numbering part or its references."""
    with zipfile.ZipFile(src_path) as src, zipfile.ZipFile(dest_path, "w") as dest:
        for info in src.infolist():
            if info.filename == "word/numbering.xml":
                continue
            data = src.read(info.filename)
            if info.filename in {"word/_rels/document.xml.rels", "[Content_Types].xml"}:
                root = ElementTree.fromstring(data)
                for child in list(root):
                    if child.get("Type", "").endswith("/numbering") or (
                        child.get("PartName") == "/word/numbering.xml"
                    ):
                        root.remove(child)
                data = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
            dest.writestr(info, data)


class TestDocxReader(unittest.TestCase):
    def test_read_headings_paragraphs_and_table(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "sample.docx")
            _write_sample_docx(path)
            book = read_docx(path, "en", "zh")
        self.assertEqual(book.fmt, "docx")
        self.assertEqual(len(book.chapters), 1)
        self.assertEqual(book.chapters[0].title, "Chapter One")
        kinds = [s.kind for s in book.chapters[0].segments]
        self.assertEqual(kinds[0], KIND_HEADING)
        self.assertEqual(book.chapters[0].segments[0].meta.get("heading_level"), 1)
        self.assertEqual(kinds[1], KIND_TEXT)
        table_segs = [s for s in book.chapters[0].segments if s.meta.get("table_id") == 0]
        self.assertEqual(len(table_segs), 4)
        self.assertEqual(
            {(s.meta["row"], s.meta["col"]): s.source for s in table_segs}[(0, 0)], "A"
        )

    def test_read_docx_without_numbering_part(self):
        with tempfile.TemporaryDirectory() as directory:
            full = os.path.join(directory, "full.docx")
            path = os.path.join(directory, "plain.docx")
            doc = DocxDocument()
            doc.add_paragraph("Hello without lists.")
            doc.save(full)
            _strip_numbering_part(full, path)
            with zipfile.ZipFile(path) as package:
                self.assertNotIn("word/numbering.xml", package.namelist())
            book = read_docx(path, "en", "zh")
        self.assertEqual(book.chapters[0].segments[0].source, "Hello without lists.")
        self.assertNotIn("list_num_id", book.chapters[0].segments[0].meta)

    def test_merged_gridspan_cells_keep_text_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "merged.docx")
            doc = DocxDocument()
            table = doc.add_table(rows=1, cols=2)
            merged = table.cell(0, 0).merge(table.cell(0, 1))
            merged.text = "Spanned"
            doc.save(path)
            book = read_docx(path, "en", "zh")
        table_segs = [s for s in book.chapters[0].segments if s.meta.get("table_id") == 0]
        self.assertEqual(len(table_segs), 2)
        by_pos = {(s.meta["row"], s.meta["col"]): s.source for s in table_segs}
        self.assertEqual(by_pos[(0, 0)], "Spanned")
        self.assertEqual(by_pos[(0, 1)], "")

    def test_multi_paragraph_cell_styles_shift_to_joined_offsets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "cell.docx")
            doc = DocxDocument()
            table = doc.add_table(rows=1, cols=1)
            cell = table.cell(0, 0)
            first = cell.paragraphs[0]
            first.add_run("Bold title.")
            first.runs[0].bold = True
            cell.add_paragraph("Plain body text.")
            doc.save(path)
            book = read_docx(path, "en", "zh")
        segment = next(s for s in book.chapters[0].segments if s.meta.get("table_id") == 0)
        joined = segment.source
        self.assertEqual(joined, "Bold title.\nPlain body text.")
        items = segment.meta["docx_styles"]["items"]
        self.assertEqual(len(items), 1)
        bold = items[0]
        self.assertTrue(bold.get("bold"))
        self.assertEqual(joined[bold["source_start"] : bold["source_end"]], "Bold title.")

    def test_uniform_multi_paragraph_cell_keeps_compact_style(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "uniform.docx")
            doc = DocxDocument()
            table = doc.add_table(rows=1, cols=1)
            cell = table.cell(0, 0)
            cell.paragraphs[0].add_run("Bold one.")
            cell.paragraphs[0].runs[0].bold = True
            second = cell.add_paragraph("")
            second.add_run("Bold two.").bold = True
            doc.save(path)
            book = read_docx(path, "en", "zh")
        segment = next(s for s in book.chapters[0].segments if s.meta.get("table_id") == 0)
        self.assertEqual(segment.source, "Bold one.\nBold two.")
        self.assertTrue(segment.meta.get("docx_style", {}).get("bold"))
        self.assertNotIn("docx_styles", segment.meta)

    def test_load_document_routes_docx(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "sample.docx")
            _write_sample_docx(path)
            book = load_document(path, "en", "zh")
        self.assertEqual(book.fmt, "docx")

    def test_uniform_style_skips_mixed_meta(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "styled.docx")
            doc = DocxDocument()
            paragraph = doc.add_paragraph()
            run = paragraph.add_run("All bold blue")
            run.bold = True
            run.font.color.rgb = RGBColor(0x00, 0x00, 0xFF)
            doc.save(path)
            book = read_docx(path, "en", "zh")
        segment = book.chapters[0].segments[0]
        self.assertEqual(segment.meta.get("docx_style", {}).get("bold"), True)
        self.assertEqual(segment.meta.get("docx_style", {}).get("color"), "0000FF")
        self.assertNotIn("docx_styles", segment.meta)

    def test_mixed_runs_record_style_spans(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "mixed.docx")
            doc = DocxDocument()
            paragraph = doc.add_paragraph()
            red = paragraph.add_run("Red ")
            red.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)
            paragraph.add_run("plain")
            doc.save(path)
            book = read_docx(path, "en", "zh")
        segment = book.chapters[0].segments[0]
        self.assertNotIn("docx_style", segment.meta)
        items = segment.meta["docx_styles"]["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source_start"], 0)
        self.assertEqual(items[0]["source_end"], 4)
        self.assertEqual(items[0]["color"], "FF0000")

    def test_toc_line_with_visible_number_skips_list_meta(self):
        """Visible TOC numbering such as 1. Title must not receive automatic numbering too."""
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "toc.docx")
            doc = DocxDocument()
            doc.add_heading("Contents", level=1)
            # Simulate a TOC line with invalid numPr and an existing visible number.
            doc.add_paragraph("1. The myth of primitive society", style="List Number")
            doc.save(path)
            book = read_docx(path, "en", "zh")
            toc = next(s for s in book.chapters[0].segments if s.source.startswith("1. The myth"))
            self.assertIsNone(toc.meta.get("list_num_id"))
            self.assertIsNone(toc.meta.get("list_fmt"))

    def test_list_number_meta_and_export(self):
        from docx.oxml.ns import qn

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "list.docx")
            doc = DocxDocument()
            doc.add_paragraph("One", style="List Number")
            doc.add_paragraph("Two", style="List Number")
            doc.save(path)
            book = read_docx(path, "en", "zh")
            segment = book.chapters[0].segments[0]
            self.assertEqual(segment.meta.get("list_fmt"), "decimal")
            self.assertIsInstance(segment.meta.get("list_num_id"), int)
            store = FileStorage(os.path.join(directory, "state", "list"))
            store.save_manifest(
                {
                    "title": "list",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_path": path,
                    "source_sha256": "x",
                    "chapters": [
                        {
                            "index": 0,
                            "title": book.chapters[0].title,
                            "status": STATUS_DONE,
                        }
                    ],
                }
            )
            chapter = book.chapters[0]
            for item in chapter.segments:
                item.target = item.source
            store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            _assemble_docx(store, out_path)
            result = DocxDocument(out_path)
            first = result.paragraphs[0]
            style = first.style
            style_name = style.name if style is not None and style.name is not None else ""
            self.assertTrue(style_name.startswith("List Number"))
            num_pr = first._p.pPr.find(qn("w:numPr")) if first._p.pPr is not None else None
            self.assertIsNotNone(num_pr)

    def test_bilingual_export_keeps_list_numbering_on_target_only(self):
        from docx.oxml.ns import qn

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "list.docx")
            doc = DocxDocument()
            doc.add_paragraph("One", style="List Number")
            doc.add_paragraph("Two", style="List Number")
            doc.save(path)
            book = read_docx(path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state", "list"))
            store.save_manifest(
                {
                    "title": "list",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_path": path,
                    "source_sha256": "x",
                    "chapters": [
                        {
                            "index": 0,
                            "title": book.chapters[0].title,
                            "status": STATUS_DONE,
                        }
                    ],
                }
            )
            for item in book.chapters[0].segments:
                item.target = "译" + item.source
            store.save_chapter(book.chapters[0])
            out_path = os.path.join(directory, "out.docx")
            _assemble_docx(store, out_path, bilingual=True)
            result = DocxDocument(out_path)
            paragraphs = [p for p in result.paragraphs if p.text]
            self.assertEqual([p.text for p in paragraphs], ["译One", "One", "译Two", "Two"])
            num_ids = []
            for paragraph in paragraphs:
                target_side = paragraph.text.startswith("译")
                style_name = paragraph.style.name if paragraph.style is not None else ""
                assert isinstance(style_name, str)
                self.assertEqual(
                    style_name.startswith("List Number"),
                    target_side,
                    paragraph.text,
                )
                num_pr = paragraph._p.find(f"{qn('w:pPr')}/{qn('w:numPr')}")
                self.assertEqual(num_pr is not None, target_side)
                if num_pr is not None:
                    num_ids.append(num_pr.find(qn("w:numId")).get(qn("w:val")))
            # A different numId (including one inherited from the template)
            # would start a different list rather than continue the first item.
            self.assertEqual(num_ids[0], num_ids[1])


class TestDocxStyles(unittest.TestCase):
    def test_proportional_fallback_maps_ranges(self):
        items = [
            {
                "id": "s0",
                "mode": "range",
                "source_start": 0,
                "source_end": 4,
                "color": "FF0000",
            }
        ]
        placements = proportional_range_placements("Red plain", "红的 普通", items)
        self.assertEqual(len(placements), 1)
        self.assertEqual(placements[0]["status"], "fallback")
        self.assertLess(placements[0]["target_start"], placements[0]["target_end"])
        self.assertEqual(placements[0]["color"], "FF0000")

    def test_merge_keeps_good_spans_and_inherits_style(self):
        items = [
            {
                "id": "s0",
                "mode": "range",
                "source_start": 0,
                "source_end": 10,
                "bold": True,
            },
            {
                "id": "s1",
                "mode": "range",
                "source_start": 20,
                "source_end": 30,
                "italic": True,
            },
        ]
        placements = [
            {
                "id": "s0",
                "mode": "range",
                "target_start": 0,
                "target_end": 4,
                "status": "aligned",
                "method": "llm_markers",
            },
            {
                "id": "s1",
                "mode": "range",
                "target_start": 10,
                "target_end": 10,
                "status": "fallback",
                "method": "paragraph_end",
            },
        ]
        merged, any_fallback = merge_align_results("x" * 40, "y" * 20, items, placements)
        self.assertTrue(any_fallback)
        self.assertEqual(merged[0]["method"], "llm_markers")
        self.assertEqual(merged[0]["bold"], True)
        self.assertEqual(merged[1]["method"], "proportional_source_range")
        self.assertEqual(merged[1]["italic"], True)

    def test_assemble_applies_uniform_bold(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "bold.docx")
            src = DocxDocument()
            paragraph = src.add_paragraph()
            run = paragraph.add_run("Hello")
            run.bold = True
            run.font.name = "Times New Roman"
            src.save(path)
            book = read_docx(path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state", "bold"))
            store.save_manifest(
                {
                    "title": "bold",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_path": path,
                    "source_sha256": "x",
                    "chapters": [
                        {
                            "index": 0,
                            "title": book.chapters[0].title,
                            "status": STATUS_DONE,
                        }
                    ],
                }
            )
            chapter = book.chapters[0]
            chapter.segments[0].target = "你好"
            store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            _assemble_docx(store, out_path)
            result = DocxDocument(out_path)
            runs = [run for p in result.paragraphs for run in p.runs if run.text.strip()]
            self.assertTrue(runs)
            self.assertTrue(runs[0].bold)
            self.assertEqual(runs[0].font.name, "宋体")

    def test_untranslated_source_fallback_skips_song_font(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "src.docx")
            src = DocxDocument()
            paragraph = src.add_paragraph()
            run = paragraph.add_run("Hello")
            run.font.name = "Times New Roman"
            src.save(path)
            book = read_docx(path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state", "src"))
            store.save_manifest(
                {
                    "title": "src",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_path": path,
                    "source_sha256": "x",
                    "chapters": [
                        {
                            "index": 0,
                            "title": book.chapters[0].title,
                            "status": STATUS_DONE,
                        }
                    ],
                }
            )
            chapter = book.chapters[0]
            # An empty target falls back to source during export.
            chapter.segments[0].target = None
            store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            _assemble_docx(store, out_path)
            result = DocxDocument(out_path)
            runs = [run for p in result.paragraphs for run in p.runs if run.text.strip()]
            self.assertTrue(runs)
            self.assertEqual(runs[0].text, "Hello")
            self.assertNotEqual(runs[0].font.name, "宋体")

    def test_assemble_preserves_center_and_mixed_bold_without_placements(self):
        """Export must preserve centering and mixed bold via proportional fallback before
        alignment runs.
        """
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import RGBColor

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "mixed.docx")
            src = DocxDocument()
            title = src.add_heading("Title", level=1)
            title.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph = src.add_paragraph()
            bold = paragraph.add_run("Adam Kuper")
            bold.bold = True
            bold.font.color.rgb = RGBColor(0x11, 0x22, 0x33)
            paragraph.add_run(" is a writer.")
            src.save(path)
            book = read_docx(path, "en", "zh")
            self.assertEqual(book.chapters[0].segments[0].meta.get("align"), "center")
            store = FileStorage(os.path.join(directory, "state", "mixed"))
            store.save_manifest(
                {
                    "title": "mixed",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_path": path,
                    "source_sha256": "x",
                    "chapters": [
                        {
                            "index": 0,
                            "title": book.chapters[0].title,
                            "status": STATUS_DONE,
                        }
                    ],
                }
            )
            chapter = book.chapters[0]
            for segment in chapter.segments:
                segment.target = segment.source
            store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            _assemble_docx(store, out_path)
            result = DocxDocument(out_path)
            self.assertEqual(result.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.CENTER)
            adam = next(p for p in result.paragraphs if p.text.startswith("Adam Kuper"))
            first = next(run for run in adam.runs if run.text.startswith("Adam"))
            self.assertTrue(first.bold)
            self.assertEqual(str(first.font.color.rgb), "112233")


class TestDocxAssemble(unittest.TestCase):
    def test_markdown_heading_levels_survive_chapter_only_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "headings.md")
            with open(path, "w", encoding="utf-8") as source:
                source.write(
                    "\n\n".join(
                        f"{'#' * level} Title {level}\n\nBody {level}." for level in range(1, 7)
                    )
                )
            book = load_document(path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state", "headings"))
            store.save_manifest(
                {
                    "title": "headings",
                    "fmt": book.fmt,
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_path": path,
                    "source_sha256": "x",
                    "chapters": [
                        {"index": chapter.index, "title": chapter.title, "status": STATUS_DONE}
                        for chapter in book.chapters
                    ],
                }
            )
            for level, chapter in enumerate(book.chapters, start=1):
                self.assertEqual(chapter.meta["heading_level"], level)
                for segment in chapter.segments:
                    self.assertIsNone(segment.target)
                    if segment.kind == KIND_HEADING:
                        segment.meta.pop("heading_level", None)
                store.save_chapter(chapter)

            written = assemble(
                store, path, out_format="docx", out_path=os.path.join(directory, "out.docx")
            )
            paragraphs = [p for p in DocxDocument(written).paragraphs if p.text.strip()]
            actual = []
            for paragraph in paragraphs:
                style = paragraph.style
                assert style is not None
                actual.append((paragraph.text, style.name))
            self.assertEqual(
                actual,
                [
                    item
                    for level in range(1, 7)
                    for item in [
                        (f"Title {level}", f"Heading {level}"),
                        (f"Body {level}.", "Normal"),
                    ]
                ],
            )

    def test_assemble_rebuilds_headings_and_table(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "sample.docx")
            _write_sample_docx(path)
            book = read_docx(path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state", "sample"))
            store.save_manifest(
                {
                    "title": "sample",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_path": path,
                    "source_sha256": "x",
                    "chapters": [
                        {
                            "index": 0,
                            "title": book.chapters[0].title,
                            "status": STATUS_DONE,
                            "title_translated": "第一章",
                        }
                    ],
                }
            )
            chapter = book.chapters[0]
            for segment in chapter.segments:
                segment.target = f"译:{segment.source}"
            store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            written = _assemble_docx(store, out_path)
            self.assertEqual(written, out_path)
            result = DocxDocument(out_path)
            texts = [p.text for p in result.paragraphs if p.text.strip()]
            self.assertIn("译:Chapter One", texts)
            self.assertIn("译:Hello world.", texts)
            self.assertEqual(len(result.tables), 1)
            self.assertEqual(result.tables[0].cell(0, 0).text.strip(), "译:A")
            self.assertEqual(result.tables[0].cell(1, 1).text.strip(), "译:D")

            via_writer = assemble(store, path, out_format="docx")
            self.assertTrue(via_writer.endswith(".docx"))
            self.assertTrue(os.path.isfile(via_writer))

    def test_assemble_docx_restores_source_images(self):
        def png_bytes(width, height):
            def chunk(tag, data):
                return (
                    struct.pack(">I", len(data))
                    + tag
                    + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
                )

            header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
            row = b"\x00" + b"\x00\x00\x00\xff" * width
            return (
                b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", header)
                + chunk(b"IDAT", zlib.compress(row * height))
                + chunk(b"IEND", b"")
            )

        png = png_bytes(1, 1)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "images.docx")
            source = DocxDocument()
            source.add_heading("Chapter One", level=1)
            source.add_paragraph("Before the picture.")
            source.add_picture(io.BytesIO(png))
            source.save(path)
            self.assertEqual(read_docx_media(path), [("word/media/image1.png", "image/png", png)])
            book = read_docx(path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state", "images"))
            store.save_manifest(
                {
                    "title": "images",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_sha256": "x",
                    "chapters": [
                        {"index": c.index, "title": c.title, "status": STATUS_DONE}
                        for c in book.chapters
                    ],
                }
            )
            for chapter in book.chapters:
                for segment in chapter.segments:
                    segment.target = f"译:{segment.source}"
                store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            self.assertEqual(assemble(store, path, out_path, out_format="docx"), out_path)
            with zipfile.ZipFile(out_path) as archive:
                self.assertIn("word/media/image1.png", archive.namelist())
                self.assertEqual(archive.read("word/media/image1.png"), png)
                relationships = archive.read("word/_rels/document.xml.rels").decode("utf-8")
                self.assertIn("relationships/image", relationships)
                self.assertIn('Target="media/image1.png"', relationships)
                content_types = archive.read("[Content_Types].xml").decode("utf-8")
                self.assertIn('Extension="png"', content_types)
                body = archive.read("word/document.xml").decode("utf-8")
                self.assertIn("<w:drawing>", body)
                self.assertIn('r:embed="rId3"', body)
            restored = DocxDocument(out_path)
            self.assertEqual(len(restored.inline_shapes), 1)
            self.assertIn("译:Before the picture.", [p.text for p in restored.paragraphs])

    def test_assemble_docx_skips_media_for_unreadable_source(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "sample.docx")
            _write_sample_docx(path)
            book = read_docx(path, "en", "zh")
            missing = os.path.join(directory, "missing.docx")
            with self.assertRaises(ValueError):
                read_docx_media(missing)
            store = FileStorage(os.path.join(directory, "state", "sample"))
            store.save_manifest(
                {
                    "title": "sample",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_sha256": "x",
                    "chapters": [
                        {"index": 0, "title": book.chapters[0].title, "status": STATUS_DONE}
                    ],
                }
            )
            chapter = book.chapters[0]
            for segment in chapter.segments:
                segment.target = segment.source
            store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            _assemble_docx(store, out_path, source_path=missing)
            with zipfile.ZipFile(out_path) as archive:
                self.assertNotIn("word/media/image1.png", archive.namelist())

    def test_assemble_docx_interrupted_media_publish_leaves_no_residue(self):
        def png_bytes(width, height):
            def chunk(tag, data):
                return (
                    struct.pack(">I", len(data))
                    + tag
                    + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
                )

            header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
            row = b"\x00" + b"\x00\x00\x00\xff" * width
            return (
                b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", header)
                + chunk(b"IDAT", zlib.compress(row * height))
                + chunk(b"IEND", b"")
            )

        png = png_bytes(1, 1)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "images.docx")
            source = DocxDocument()
            source.add_heading("Chapter One", level=1)
            source.add_paragraph("Before the picture.")
            source.add_picture(io.BytesIO(png))
            source.save(path)
            book = read_docx(path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state", "images"))
            store.save_manifest(
                {
                    "title": "images",
                    "fmt": "docx",
                    "source_lang": "en",
                    "target_lang": "zh",
                    "source_sha256": "x",
                    "chapters": [
                        {"index": c.index, "title": c.title, "status": STATUS_DONE}
                        for c in book.chapters
                    ],
                }
            )
            for chapter in book.chapters:
                for segment in chapter.segments:
                    segment.target = f"译:{segment.source}"
                store.save_chapter(chapter)
            out_path = os.path.join(directory, "out.docx")
            seen: list[str] = []

            def interrupted_replace(src, dst):
                seen.append(os.path.basename(str(src)))
                raise OSError("simulated export interruption")

            with patch(
                "wenyi_core.files.publish.os.replace",
                side_effect=interrupted_replace,
            ):
                with self.assertRaises(OSError):
                    assemble(store, path, out_path, out_format="docx")
            self.assertEqual(len(seen), 1)
            self.assertRegex(seen[0], r"^\.wenyi-[0-9a-f]{32}\.tmp$")
            self.assertFalse(os.path.exists(out_path))
            self.assertEqual(sorted(os.listdir(directory)), ["images.docx", "state"])


class TestDocxCliDefaults(unittest.TestCase):
    def testresolve_output_format_defaults(self):
        self.assertEqual(resolve_output_format("a.docx", None), "docx")
        for extension in ("html", "htm", "xhtml", "HTML"):
            self.assertEqual(resolve_output_format(f"a.{extension}", None), "html")
        self.assertEqual(resolve_output_format("a.epub", None), "epub")
        self.assertEqual(resolve_output_format("a.docx", "epub"), "epub")
        self.assertEqual(resolve_output_format("a.txt", "docx"), "docx")

    def test_translate_docx_defaults_out_format(self):
        captured: dict = {}

        class FakeOrchestrator:
            def __init__(self, config, client=None, *, allow_glossary_notes=False):
                self.client = FakeClient()
                del client
                captured["config"] = config

            def run_all(self, input_path, **kwargs):
                captured["input"] = input_path
                captured["kwargs"] = kwargs
                store = MagicMock(run_dir="state/sample")
                store.load_manifest.return_value = {"chapters": [{"status": "done"}]}
                store.stats.return_value = {"terms": 0}
                store.load_usage.return_value = {}
                return {
                    "store": store,
                    "outputs": ["output/sample.zh.docx"],
                    "output": "output/sample.zh.docx",
                }

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "sample.docx")
            _write_sample_docx(path)
            with (
                patch(
                    "wenyi_cli.commands.context.CommandContext.load_config",
                    return_value=Config.from_dict({"llm": {"preset": "fake"}}),
                ),
                patch("wenyi_core.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            ):
                result = CliRunner().invoke(app, ["translate", path])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["kwargs"].get("out_format"), "docx")

    def test_format_docx_is_accepted(self):
        cfg = Config.from_dict({"llm": {"preset": "fake"}})
        captured: dict = {}

        class FakeOrchestrator:
            def __init__(self, config, client=None, *, allow_glossary_notes=False):
                self.client = FakeClient()
                del client

            def run_all(self, input_path, **kwargs):
                captured["kwargs"] = kwargs
                store = MagicMock(run_dir="state/sample")
                store.load_manifest.return_value = {"chapters": [{"status": "done"}]}
                store.stats.return_value = {"terms": 0}
                store.load_usage.return_value = {}
                return {
                    "store": store,
                    "outputs": ["output/book.zh.docx"],
                    "output": "output/book.zh.docx",
                }

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "book.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("Hello.\n")
            with (
                patch("wenyi_cli.commands.context.CommandContext.load_config", return_value=cfg),
                patch("wenyi_core.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            ):
                result = CliRunner().invoke(app, ["translate", path, "--format", "docx"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["kwargs"].get("out_format"), "docx")


if __name__ == "__main__":
    unittest.main()

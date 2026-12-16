"""PDF/HTML/Markdown ingestion and export integration tests."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from bs4 import BeautifulSoup
from bs4.element import Comment
from wenyi_cli.commands.validation import runstore_for
from wenyi_core import BookExport
from wenyi_core.config import Config
from wenyi_core.formats.assemble.epub_package import EpubChapter, EpubTocEntry, write_epub
from wenyi_core.formats.assemble.writer import assemble
from wenyi_core.formats.ingest.pdf_reader import pdf_cache_epub_path
from wenyi_core.formats.ingest.segmenter import load_document
from wenyi_core.glossary.store import GlossaryStore, GlossaryTerm
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.document import Document
from wenyi_core.models.errors import MinerUError
from wenyi_core.pipeline.orchestrator import Orchestrator
from wenyi_core.storage.file import FileStorage
from wenyi_core.storage.run_store import RunStore, source_sha256

from tests.fake_llm import routing_handler
from tests.pipeline_fixtures import require_file_storage

_HTML = """\
<!doctype html>
<html>
<head><meta charset="utf-8"><title>Sample</title></head>
<body>
<h1>Chapter One</h1><p>First paragraph.</p>
<h2>Chapter Two</h2><p>Second paragraph.</p>
</body>
</html>
"""


def _set_test_targets(store: FileStorage) -> None:
    manifest = store.load_manifest()
    for chapter_info in manifest["chapters"]:
        chapter = store.load_chapter(chapter_info["index"])
        for segment in chapter.segments:
            segment.target = f"译{chapter.index}-{segment.index}"
        store.save_chapter(chapter)


def _initialize_test_store(store: FileStorage, document: Document) -> None:
    """Commit a parsed document using the current manifest-last store protocol."""
    manifest = store.stage_document(document)
    manifest["initialized"] = True
    store.save_manifest(manifest)


class TestPdfIngest(unittest.TestCase):
    def setUp(self):
        # Converter calls are mocked; use a synthetic credential independent of the host.
        environment = patch.dict(os.environ, {"MINERU_API_KEY": "fake-offline-mineru-token"})
        environment.start()
        self.addCleanup(environment.stop)

    @staticmethod
    def _source_epub(output, first="First paragraph."):
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        write_epub(
            output,
            title="sample",
            lang="en",
            chapters=[
                EpubChapter(
                    "one.xhtml",
                    "Chapter One",
                    f"<html><body><h1>Chapter One</h1><p>{first}</p></body></html>",
                ),
                EpubChapter(
                    "two.xhtml",
                    "Chapter Two",
                    "<html><body><h2>Chapter Two</h2><p>Second.</p></body></html>",
                ),
            ],
            toc=[
                EpubTocEntry("one.xhtml", "Chapter One"),
                EpubTocEntry("two.xhtml", "Chapter Two"),
            ],
            resources=[],
        )

    def test_pdf_reuses_source_epub_without_api_call(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"not accessed when source EPUB exists")
            cache_dir = os.path.join(directory, "state", "sample", "source")
            cached_epub = pdf_cache_epub_path(cache_dir, source_sha256(pdf_path))
            self._source_epub(cached_epub)

            document = load_document(
                pdf_path,
                "en",
                "zh",
                cache_dir=cache_dir,
                pdf_backend="mineru",
            )

        self.assertEqual(document.title, "sample")
        self.assertEqual(document.fmt, "pdf")
        self.assertEqual(document.source_path, os.path.abspath(pdf_path))
        self.assertNotIn("pdf_path", document.meta)
        self.assertNotIn("converted_html_path", document.meta)
        self.assertEqual(
            [chapter.title for chapter in document.chapters[-2:]],
            ["Chapter One", "Chapter Two"],
        )
        self.assertIn("mineru_epub_sha256", document.meta)

    def test_pdf_wraps_external_conversion_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"invalid PDF is not read because conversion is mocked")
            cache_dir = os.path.join(directory, "state", "sample", "source")

            with (
                patch(
                    "wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub",
                    side_effect=RuntimeError("connection reset"),
                ),
                pytest.raises(MinerUError, match="PDF conversion failed") as raised,
            ):
                load_document(
                    pdf_path,
                    "en",
                    "zh",
                    cache_dir=cache_dir,
                    pdf_backend="mineru",
                )

        self.assertIsNone(raised.value.__cause__)
        self.assertIsNone(raised.value.__context__)

    def test_pdf_failed_conversion_cannot_leave_a_reusable_partial_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"invalid PDF; conversion is mocked")
            cache_dir = os.path.join(directory, "state", "sample", "source")

            def write_partial_then_fail(_input: str, output: str, **_kwargs) -> None:
                os.makedirs(os.path.dirname(output), exist_ok=True)
                with open(output, "w", encoding="utf-8") as file:
                    file.write("<html><body><p>PARTIAL</p></body></html>")
                raise RuntimeError("connection reset")

            with (
                patch(
                    "wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub",
                    side_effect=write_partial_then_fail,
                ),
                self.assertRaises(MinerUError),
            ):
                load_document(pdf_path, "en", "zh", cache_dir=cache_dir, pdf_backend="mineru")

            def convert_fresh(_input: str, output: str, **_kwargs) -> None:
                self._source_epub(output, "Fresh retry.")

            with patch(
                "wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub",
                side_effect=convert_fresh,
            ) as conversion:
                document = load_document(
                    pdf_path, "en", "zh", cache_dir=cache_dir, pdf_backend="mineru"
                )

            conversion.assert_called_once()
            self.assertIn("Fresh retry.", [s.source for c in document.chapters for s in c.segments])

    def test_pdf_failed_preparation_preserves_identity_for_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"invalid PDF; conversion is mocked")
            state_dir = os.path.join(directory, "state")
            config = Config.from_dict(
                {
                    "language": {"source": "en", "target": "zh"},
                    "llm": {"preset": "fake"},
                    "pipeline": {"book_understanding": False, "pdf_backend": "mineru"},
                    "paths": {"state_dir": state_dir},
                }
            )

            with (
                patch(
                    "wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub",
                    side_effect=RuntimeError("temporary outage"),
                ),
                self.assertRaises(MinerUError),
            ):
                Orchestrator(config, client=FakeClient()).prepare_for_translation(pdf_path)

            partial = FileStorage(os.path.join(state_dir, "sample", "targets", "zh"), create=False)
            self.assertFalse(partial.exists())
            self.assertTrue(os.path.isfile(partial.initialization_path))

            def convert_fresh(_input: str, output: str, **_kwargs) -> None:
                self._source_epub(output)

            with patch(
                "wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub",
                side_effect=convert_fresh,
            ):
                store = require_file_storage(
                    Orchestrator(config, client=FakeClient()).prepare_for_translation(pdf_path)
                )

            self.assertTrue(store.exists())
            self.assertEqual(store.load_manifest()["source_sha256"], source_sha256(pdf_path))
            self.assertFalse(os.path.exists(store.initialization_path))

    def test_orchestrator_uses_state_cache_and_resume_skips_pdf_parse(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"not accessed when cached HTML exists")
            state_dir = os.path.join(directory, "state")
            cache_dir = os.path.join(state_dir, "sample", "targets", "zh", "source")
            cached_epub = pdf_cache_epub_path(cache_dir, source_sha256(pdf_path))
            self._source_epub(cached_epub)
            config = Config.from_dict(
                {
                    "language": {"source": "en", "target": "zh"},
                    "llm": {"preset": "fake"},
                    "pipeline": {"pdf_backend": "mineru"},
                    "paths": {"state_dir": state_dir},
                }
            )
            orchestrator = Orchestrator(config, client=FakeClient(handler=routing_handler))

            store = require_file_storage(orchestrator.prepare(pdf_path))
            with patch("wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub") as convert:
                resumed = orchestrator.prepare(pdf_path)
                convert.assert_not_called()
            serialized_manifest = str(store.load_manifest())

        self.assertEqual(store.run_dir, os.path.join(state_dir, "sample", "targets", "zh"))
        self.assertEqual(resumed.run_dir, store.run_dir)
        self.assertNotIn(os.path.abspath(pdf_path), serialized_manifest)
        self.assertNotIn(os.path.abspath(cached_epub), serialized_manifest)

    def test_pdf_cache_isolated_by_source_hash_after_interrupted_initialization(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"old PDF")
            state_dir = os.path.join(directory, "state")
            cache_root = os.path.join(state_dir, "sample", "targets", "zh", "source")
            stale_hash = source_sha256(pdf_path)
            self._source_epub(pdf_cache_epub_path(cache_root, stale_hash), "Stale body.")
            config = Config.from_dict(
                {
                    "language": {"source": "en", "target": "zh"},
                    "llm": {"preset": "fake"},
                    "pipeline": {"pdf_backend": "mineru"},
                    "paths": {"state_dir": state_dir},
                }
            )
            with (
                patch.object(RunStore, "save_manifest", side_effect=OSError("disk full")),
                pytest.raises(OSError, match="disk full"),
            ):
                Orchestrator(config, client=FakeClient(handler=routing_handler)).prepare(pdf_path)

            partial_store = FileStorage(os.path.join(state_dir, "sample", "targets", "zh"))
            stale_glossary = GlossaryStore(partial_store.glossary_path)
            stale_glossary.upsert_term(GlossaryTerm(source="OldBook", target="旧书"))
            stale_glossary.close()

            with open(pdf_path, "wb") as file:
                file.write(b"new PDF")
            fresh_hash = source_sha256(pdf_path)

            def convert(_input: str, output: str, **_kwargs) -> None:
                self._source_epub(output, "Fresh body.")

            with patch(
                "wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub",
                side_effect=convert,
            ) as conversion:
                store = require_file_storage(
                    Orchestrator(config, client=FakeClient(handler=routing_handler)).prepare(
                        pdf_path
                    )
                )

            conversion.assert_called_once()
            self.assertEqual(store.load_manifest()["source_sha256"], fresh_hash)
            self.assertTrue(
                any(
                    s.source == "Fresh body."
                    for chapter in store.load_manifest()["chapters"]
                    for s in store.load_chapter(chapter["index"]).segments
                )
            )
            glossary = GlossaryStore(store.glossary_path)
            try:
                self.assertIsNone(glossary.get_term("OldBook"))
            finally:
                glossary.close()

    def test_pdf_change_during_conversion_is_rejected_and_cache_is_discarded(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"PDF before conversion")
            original_hash = source_sha256(pdf_path)
            state_dir = os.path.join(directory, "state")

            def convert(_input: str, output: str, **_kwargs) -> None:
                with open(pdf_path, "wb") as file:
                    file.write(b"PDF replaced during conversion")
                self._source_epub(output)

            config = Config.from_dict(
                {
                    "language": {"source": "en", "target": "zh"},
                    "llm": {"preset": "fake"},
                    "pipeline": {"pdf_backend": "mineru"},
                    "paths": {"state_dir": state_dir},
                }
            )
            with (
                patch(
                    "wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub",
                    side_effect=convert,
                ),
                pytest.raises(ValueError, match="changed during conversion or parsing"),
            ):
                Orchestrator(config, client=FakeClient()).prepare(pdf_path)

            stale_cache = pdf_cache_epub_path(
                os.path.join(state_dir, "sample", "targets", "zh", "source"),
                original_hash,
            )
            self.assertFalse(os.path.exists(stale_cache))
            self.assertFalse(
                os.path.isfile(os.path.join(state_dir, "sample", "targets", "zh", "manifest.json"))
            )

    def test_cli_tools_locate_pdf_state_without_parsing_source(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"PDF parsing must not run for status tools")
            state_dir = os.path.join(directory, "state")
            config = Config.from_dict(
                {
                    "language": {"source": "en", "target": "zh"},
                    "llm": {"preset": "fake"},
                    "pipeline": {"pdf_backend": "mineru"},
                    "paths": {"state_dir": state_dir},
                }
            )

            with patch(
                "wenyi_core.pipeline.prepare.input_preparation.load_document",
                side_effect=AssertionError("PDF source should not be parsed"),
            ):
                store = runstore_for(config, pdf_path)

        self.assertEqual(store.run_dir, os.path.join(state_dir, "sample", "targets", "zh"))

    def test_legacy_pdf_is_not_reparsed_or_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "sample.pdf")
            with open(pdf_path, "wb") as file:
                file.write(b"original PDF")
            store = FileStorage(os.path.join(directory, "state", "sample"))
            document = Document(
                title="sample",
                fmt="pdf",
                source_path=pdf_path,
                source_lang="en",
                target_lang="zh",
                chapters=[],
            )
            _initialize_test_store(store, document)
            output_path = os.path.join(directory, "translated.epub")
            config = Config.from_dict(
                {"language": {"source": "en", "target": "zh"}, "llm": {"preset": "fake"}}
            )
            before = store.load_manifest()
            with pytest.raises(ValueError, match="retired HTML format"):
                Orchestrator(config, client=FakeClient(), storage=store).prepare(pdf_path)
            with pytest.raises(ValueError, match="retired HTML format"):
                assemble(store, pdf_path, out_path=output_path, out_format="epub")
            with pytest.raises(ValueError, match="retired HTML format"):
                BookExport(store, pdf_path)
            self.assertEqual(store.load_manifest(), before)
            self.assertFalse(os.path.exists(output_path))


class TestHtmlAndMarkdownIntegration(unittest.TestCase):
    def test_html_images_survive_translation_and_resources_are_embedded(self):
        with tempfile.TemporaryDirectory() as directory:
            os.makedirs(os.path.join(directory, "images"))
            image_path = os.path.join(directory, "images", "chart.svg")
            with open(image_path, "w", encoding="utf-8") as file:
                file.write(
                    '<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
                )
            source_path = os.path.join(directory, "sample.html")
            with open(source_path, "w", encoding="utf-8") as file:
                file.write(
                    """<html><body><h1>Chapter</h1>
                    <!-- image context must remain non-visible -->
                    <p><img src="images/chart.svg"/>Before text.</p>
                    <p>Middle <img src="images/chart.svg"/> text.</p>
                    <figure><picture><source srcset="images/chart.svg"/>
                    <img src="images/chart.svg"/></picture>
                    <figcaption>Visible caption.</figcaption></figure>
                    </body></html>"""
                )
            document = load_document(source_path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state"))
            _initialize_test_store(store, document)
            _set_test_targets(store)
            output_path = os.path.join(directory, "output", "translated.html")

            assemble(store, source_path, out_path=output_path, out_format="html")
            with open(output_path, encoding="utf-8") as file:
                rendered = BeautifulSoup(file.read(), "html.parser")

            self.assertEqual(len(rendered.find_all("img")), 3)
            self.assertIsNotNone(rendered.find(string=lambda node: isinstance(node, Comment)))
            self.assertNotIn("image context must remain non-visible", rendered.get_text())
            self.assertIsNotNone(rendered.find("figcaption"))
            mixed = rendered.find("p", string=None)
            self.assertIsNotNone(mixed)
            with open(image_path, "rb") as image_file:
                expected_image = image_file.read()
            for image in rendered.find_all("img"):
                src = image.get("src")
                self.assertIsInstance(src, str)
                assert isinstance(src, str)
                self.assertTrue(src.startswith("data:image/svg+xml;base64,"))
                self.assertEqual(
                    base64.b64decode(src.split(",", 1)[1]),
                    expected_image,
                )
            source = rendered.find("source")
            self.assertIsNotNone(source)
            image = rendered.find("img")
            assert source is not None and image is not None
            self.assertEqual(source.get("srcset"), image.get("src"))
            self.assertFalse(os.path.exists(os.path.splitext(output_path)[0] + ".assets"))

    def test_html_images_are_packaged_in_generated_epub(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = os.path.join(directory, "sample.html")
            with open(source_path, "w", encoding="utf-8") as file:
                file.write(
                    """<html><body><h1>Chapter</h1>
                    <p>Before <img alt="dot"
                    src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="/>
                    after.</p></body></html>"""
                )
            document = load_document(source_path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state"))
            _initialize_test_store(store, document)
            _set_test_targets(store)
            output_path = os.path.join(directory, "translated.epub")

            assemble(
                store,
                source_path,
                out_path=output_path,
                out_format="epub",
                about_page=False,
            )
            with zipfile.ZipFile(output_path) as archive:
                names = archive.namelist()
                chapter_name = next(name for name in names if name.endswith("/ch0.xhtml"))
                chapter = BeautifulSoup(archive.read(chapter_name), "html.parser")
                package_name = next(name for name in names if name.endswith(".opf"))
                package = BeautifulSoup(archive.read(package_name), "xml")
                image = chapter.find("img")
                self.assertIsNotNone(image)
                assert image is not None
                src = image.get("src")
                self.assertIsInstance(src, str)
                assert isinstance(src, str)
                asset_name = next(name for name in names if name.endswith(src))
                self.assertTrue(archive.read(asset_name).startswith(b"GIF"))
                package_title = package.find("dc:title")
                self.assertIsNotNone(package_title)
                assert package_title is not None
                self.assertEqual(
                    package_title.get_text(),
                    "sample-wenyi-zh",
                )

    def test_html_export_has_one_head_and_translated_content(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = os.path.join(directory, "sample.html")
            with open(source_path, "w", encoding="utf-8") as file:
                file.write(_HTML)
            document = load_document(source_path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state"))
            _initialize_test_store(store, document)
            _set_test_targets(store)
            output_path = os.path.join(directory, "nested", "translated.html")

            assemble(
                store,
                source_path,
                out_path=output_path,
                out_format="html",
            )
            with open(output_path, encoding="utf-8") as file:
                rendered = BeautifulSoup(file.read(), "html.parser")

        self.assertEqual(len(rendered.find_all("head")), 1)
        assert rendered.title is not None
        self.assertEqual(rendered.title.get_text(), "Sample")
        self.assertIn("译0-0", rendered.get_text())
        self.assertIsNone(rendered.select_one("[data-tn-id]"))

    def test_markdown_levels_survive_html_export(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = os.path.join(directory, "sample.md")
            with open(source_path, "w", encoding="utf-8") as file:
                file.write("# One\n\nFirst.\n\n## Two\n\nSecond.\n")
            document = load_document(source_path, "en", "zh")
            self.assertEqual(
                [chapter.meta["heading_level"] for chapter in document.chapters],
                [1, 2],
            )
            store = FileStorage(os.path.join(directory, "state"))
            _initialize_test_store(store, document)
            _set_test_targets(store)
            output_path = os.path.join(directory, "translated.html")

            assemble(
                store,
                source_path,
                out_path=output_path,
                out_format="html",
            )
            with open(output_path, encoding="utf-8") as file:
                rendered = BeautifulSoup(file.read(), "html.parser")

        assert rendered.h1 is not None
        assert rendered.h2 is not None
        self.assertEqual(rendered.h1.get_text(), "译0-0")
        self.assertEqual(rendered.h2.get_text(), "译1-0")
        self.assertIn("译0-1", rendered.get_text())

    def test_bilingual_html_includes_source_style(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = os.path.join(directory, "plain.md")
            with open(source_path, "w", encoding="utf-8") as file:
                file.write("Original paragraph.\n")
            document = load_document(source_path, "en", "zh")
            store = FileStorage(os.path.join(directory, "state"))
            _initialize_test_store(store, document)
            _set_test_targets(store)
            output_path = os.path.join(directory, "translated.html")

            assemble(
                store,
                source_path,
                out_path=output_path,
                out_format="html",
                bilingual=True,
            )
            with open(output_path, encoding="utf-8") as file:
                rendered = BeautifulSoup(file.read(), "html.parser")

        self.assertIsNotNone(rendered.find("style", id="tn-bilingual-style"))
        self.assertIsNotNone(rendered.find("p", class_="tn-source"))

    def test_markdown_without_heading_uses_default_level(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = os.path.join(directory, "plain.md")
            with open(source_path, "w", encoding="utf-8") as file:
                file.write("A paragraph without a heading.\n")

            document = load_document(source_path, "en", "zh")

        self.assertEqual(len(document.chapters), 1)
        self.assertEqual(document.chapters[0].meta["heading_level"], 1)
        self.assertEqual(
            document.chapters[0].segments[0].source,
            "A paragraph without a heading.",
        )


def _babeldoc_payload() -> dict:
    return {
        "session_id": "sess-atomic",
        "paragraphs": {
            "paragraphs": [
                {
                    "id": "0:0",
                    "source": "First paragraph body.",
                    "layout_label": "plain text",
                    "page": 0,
                },
                {
                    "id": "0:1",
                    "source": "Second paragraph body.",
                    "layout_label": "plain text",
                    "page": 0,
                },
            ]
        },
    }


def _fake_inspection(monkeypatch) -> None:
    from wenyi_core.formats.ingest import pdf_babeldoc

    class FakeInspection:
        def __init__(self, _path):
            pass

        def is_image_only(self, pages=None):
            return False

        def chapter_starts(self):
            return [(0, "Chapter One")]

    monkeypatch.setattr(pdf_babeldoc, "_PdfInspection", FakeInspection)


def _bridge_returning(monkeypatch, payload: dict) -> None:
    from wenyi_core.formats.ingest import pdf_babeldoc

    bridge = MagicMock()
    bridge.extract.return_value = payload
    monkeypatch.setattr(pdf_babeldoc, "BabeldocBridgeClient", MagicMock(return_value=bridge))


def test_babeldoc_extract_cache_is_published_complete(monkeypatch, tmp_path):
    from wenyi_core.formats.ingest.pdf_babeldoc import read_pdf_babeldoc

    payload = _babeldoc_payload()
    # Reading the document consumes the paragraph slots, so keep a snapshot.
    expected = json.loads(json.dumps(payload))
    _fake_inspection(monkeypatch)
    _bridge_returning(monkeypatch, payload)
    cache_dir = tmp_path / "cache"

    read_pdf_babeldoc(
        "book.pdf", "en", "zh", bridge_url="http://bridge.test", cache_dir=str(cache_dir)
    )

    cached = cache_dir / "babeldoc_extract.json"
    assert json.loads(cached.read_text(encoding="utf-8")) == expected
    assert [path.name for path in cache_dir.iterdir()] == ["babeldoc_extract.json"]


def test_babeldoc_extract_cache_failure_keeps_no_partial_file(monkeypatch, tmp_path):
    from wenyi_core.formats.ingest import pdf_babeldoc
    from wenyi_core.formats.ingest.pdf_babeldoc import read_pdf_babeldoc

    payload = _babeldoc_payload()
    _fake_inspection(monkeypatch)
    _bridge_returning(monkeypatch, payload)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    cached = cache_dir / "babeldoc_extract.json"
    previous = '{"session_id": "previous-run"}'
    cached.write_text(previous, encoding="utf-8")

    def dump_then_fail(_payload, handle, **_kwargs):
        handle.write('{"session_id": "interrupted")')
        raise OSError("disk full")

    monkeypatch.setattr(pdf_babeldoc.json, "dump", dump_then_fail)

    with pytest.raises(OSError, match="disk full"):
        read_pdf_babeldoc(
            "book.pdf", "en", "zh", bridge_url="http://bridge.test", cache_dir=str(cache_dir)
        )

    # The interrupted dump neither replaces nor accompanies the previous cache.
    assert cached.read_text(encoding="utf-8") == previous
    assert [path.name for path in cache_dir.iterdir()] == ["babeldoc_extract.json"]


def test_babeldoc_extract_cache_failure_leaves_no_cache_without_a_previous_one(
    monkeypatch, tmp_path
):
    from wenyi_core.formats.ingest import pdf_babeldoc
    from wenyi_core.formats.ingest.pdf_babeldoc import read_pdf_babeldoc

    _fake_inspection(monkeypatch)
    _bridge_returning(monkeypatch, _babeldoc_payload())
    cache_dir = tmp_path / "cache"

    def fail_before_writing(_payload, _handle, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pdf_babeldoc.json, "dump", fail_before_writing)

    with pytest.raises(OSError, match="disk full"):
        read_pdf_babeldoc(
            "book.pdf", "en", "zh", bridge_url="http://bridge.test", cache_dir=str(cache_dir)
        )

    assert not cache_dir.joinpath("babeldoc_extract.json").exists()
    assert [path.name for path in cache_dir.iterdir() if path.suffix == ".tmp"] == []


if __name__ == "__main__":
    unittest.main()

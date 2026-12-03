"""Tests for Wenyi's BabelDOC bridge HTTP client (no babeldoc import)."""

from __future__ import annotations

import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest
from wenyi_core.formats.assemble.pdf_writer import _assemble_pdf
from wenyi_core.formats.ingest.pdf_babeldoc import _is_image_only_pdf, read_pdf_babeldoc
from wenyi_core.formats.pdf_bridge.client import BabeldocBridgeClient, BabeldocBridgeError


class BabeldocBridgeClientTests(unittest.TestCase):
    def test_explicit_omission_requires_capability_and_is_forwarded(self):
        import tempfile

        client = BabeldocBridgeClient("http://bridge.test")
        capabilities = ["annotation-best-effort-v1", "protected-objects-v1"]
        annotations = {
            "0:0": {
                "protected_objects": True,
                "omitted_protected_objects": ["formula:1"],
                "target_digest": "synthetic",
                "placements": [],
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.pdf"
            with (
                patch.object(client, "health", return_value={"capabilities": capabilities}),
                patch("wenyi_core.formats.pdf_bridge.client.httpx.stream") as stream,
            ):
                with pytest.raises(BabeldocBridgeError, match="omission support"):
                    client.fillback(
                        "session", {"0:0": "译文"}, out_path=output, annotations=annotations
                    )
                stream.assert_not_called()
                capabilities.append("protected-object-omission-v1")
                response = stream.return_value.__enter__.return_value
                response.status_code = 200
                response.iter_bytes.return_value = iter([b"%PDF-", b"synthetic"])
                response.headers = {}
                client.fillback(
                    "session", {"0:0": "译文"}, out_path=output, annotations=annotations
                )
                self.assertEqual(stream.call_args.kwargs["json"]["annotations"], annotations)
                self.assertEqual(output.read_bytes(), b"%PDF-synthetic")

    def test_protected_objects_require_bridge_capability_before_publication(self):
        import tempfile

        client = BabeldocBridgeClient("http://bridge.test")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "existing.pdf"
            output.write_bytes(b"unchanged")
            with (
                patch.object(
                    client,
                    "health",
                    return_value={
                        "capabilities": ["annotation-best-effort-v1"],
                    },
                ),
                patch("wenyi_core.formats.pdf_bridge.client.httpx.stream") as stream,
            ):
                with pytest.raises(BabeldocBridgeError, match="protected object"):
                    client.fillback(
                        "session",
                        {"0:0": "译文"},
                        out_path=output,
                        annotations={"0:0": {"protected_objects": True}},
                    )
                stream.assert_not_called()
                self.assertEqual(output.read_bytes(), b"unchanged")

    def test_interrupted_pdf_stream_keeps_previous_export(self):
        import tempfile

        class Interrupted(httpx.SyncByteStream):
            def __iter__(self):
                yield b"%PDF-" + b"x" * (256 * 1024)
                raise httpx.ReadError("interrupted")

        @contextmanager
        def stream(*args, **kwargs):
            response = httpx.Response(200, stream=Interrupted())
            try:
                yield response
            finally:
                response.close()

        client = BabeldocBridgeClient("http://bridge.test")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "existing.pdf"
            output.write_bytes(b"unchanged")
            with (
                patch.object(client, "health", return_value={}),
                patch("wenyi_core.formats.pdf_bridge.client.httpx.stream", stream),
                patch("wenyi_core.formats.pdf_bridge.client._sleep"),
                pytest.raises(BabeldocBridgeError, match="interrupted"),
            ):
                client.fillback("session", {"0:0": "text"}, out_path=output)
            self.assertEqual(output.read_bytes(), b"unchanged")
            self.assertEqual(list(Path(directory).iterdir()), [output])

    def test_scoped_connection_keeps_saved_url_and_credentials_separate(self):
        from wenyi_core.formats.pdf_bridge.connection import (
            BridgeConnection,
            resolve_connection,
            use_bridge_connection,
        )

        logical = "http://127.0.0.1:8765"
        local = BridgeConnection(
            "http://127.0.0.1:12345", {"Authorization": "Bearer synthetic"}, trust_env=False
        )
        client = BabeldocBridgeClient(logical)
        with use_bridge_connection(lambda url: local):
            with patch("wenyi_core.formats.pdf_bridge.client.httpx.get") as get:
                client.health()
                self.assertEqual(get.call_args.args[0], local.url + "/health")
                self.assertEqual(get.call_args.kwargs["headers"], local.headers)
                self.assertFalse(get.call_args.kwargs["trust_env"])
            with use_bridge_connection(None):
                self.assertEqual(resolve_connection(logical).url, logical)
            self.assertEqual(resolve_connection(logical), local)
        self.assertEqual(client.base_url, logical)
        self.assertEqual(resolve_connection(logical).headers, {})
        self.assertNotIn("synthetic", repr(local))

    def test_fillback_sends_all_paragraphs_in_one_request_with_configured_timeout(self):
        translations = {f"0:{index}": f"译文 {index}" for index in range(33)}
        with (
            patch(
                "wenyi_core.formats.assemble.pdf_writer.fillback_from_store",
                return_value=("session", "http://bridge.test", translations, {}),
            ),
            patch("wenyi_core.formats.assemble.pdf_writer.BabeldocBridgeClient") as client_class,
        ):
            result = _assemble_pdf(
                MagicMock(),
                "source.pdf",
                "output.pdf",
                timeout=3600,
            )

        client_class.assert_called_once_with("http://bridge.test", timeout=3600)
        client_class.return_value.fillback.assert_called_once_with(
            "session",
            translations,
            out_path="output.pdf",
        )
        self.assertIs(result, client_class.return_value.fillback.return_value)

    def test_health_wraps_connection_errors(self):
        client = BabeldocBridgeClient("http://127.0.0.1:9")
        with patch("wenyi_core.formats.pdf_bridge.client.httpx.get", side_effect=OSError("down")):
            with self.assertRaises(BabeldocBridgeError):
                client.health()

    def test_extract_posts_multipart(self):
        client = BabeldocBridgeClient("http://bridge.test")
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
            handle.write(b"%PDF-1.4 mock")
            pdf_path = Path(handle.name)
        try:
            health = MagicMock()
            health.raise_for_status = MagicMock()
            health.json.return_value = {"ok": True}
            extract = MagicMock()
            extract.status_code = 200
            extract.json.return_value = {
                "session_id": "abc",
                "paragraphs": {"paragraphs": [{"id": "0:1", "source": "Hello world here"}]},
            }
            with (
                patch("wenyi_core.formats.pdf_bridge.client.httpx.get", return_value=health),
                patch(
                    "wenyi_core.formats.pdf_bridge.client.httpx.post", return_value=extract
                ) as post,
            ):
                payload = client.extract(pdf_path, pages="15")
            self.assertEqual(payload["session_id"], "abc")
            args, kwargs = post.call_args
            self.assertTrue(str(args[0]).endswith("/extract"))
            self.assertEqual(kwargs["data"].get("pages"), "15")
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_read_pdf_babeldoc_builds_segments(self):
        payload = {
            "session_id": "sess1",
            "paragraphs": {
                "paragraphs": [
                    {
                        "id": "14:1",
                        "source": "Organization",
                        "layout_label": "title",
                        "page": 14,
                        "index": 1,
                    },
                    {
                        "id": "14:2",
                        "source": "This chapter introduces methods.",
                        "layout_label": "plain text",
                        "page": 14,
                        "index": 2,
                    },
                ]
            },
        }
        fake = MagicMock()
        fake.extract.return_value = payload
        with (
            patch("wenyi_core.formats.ingest.pdf_babeldoc.BabeldocBridgeClient", return_value=fake),
            tempfile_directory() as cache_dir,
        ):
            doc = read_pdf_babeldoc(
                "book.pdf",
                "en",
                "zh",
                bridge_url="http://bridge.test",
                pages="15",
                cache_dir=cache_dir,
            )
            self.assertTrue(doc.meta.get("babeldoc"))
            self.assertEqual(doc.meta.get("babeldoc_session_id"), "sess1")
            self.assertEqual(len(doc.chapters), 1)
            self.assertEqual(len(doc.chapters[0].segments), 2)
            self.assertEqual(doc.chapters[0].segments[0].kind, "heading")
            self.assertEqual(doc.chapters[0].segments[0].meta.get("babeldoc_id"), "14:1")
            cache = Path(cache_dir) / "babeldoc_extract.json"
            self.assertTrue(cache.is_file())
            saved = json.loads(cache.read_text(encoding="utf-8"))
            self.assertEqual(saved["session_id"], "sess1")

    def test_image_only_detection_accepts_an_ocr_text_layer(self):
        page = MagicMock()
        page.extract_text.return_value = "Recognized text"
        reader = MagicMock()
        reader.pages = [page]

        with patch("pypdf.PdfReader", return_value=reader):
            self.assertFalse(_is_image_only_pdf("ocr.pdf"))

    def test_image_only_detection_honors_selected_pages(self):
        text_page = MagicMock()
        text_page.extract_text.return_value = "Digital text"
        image_page = MagicMock()
        image_page.extract_text.return_value = ""
        image_page.get.return_value = {"/XObject": {"/scan": {"/Subtype": "/Image"}}}
        reader = MagicMock()
        reader.pages = [text_page, image_page]

        with patch("pypdf.PdfReader", return_value=reader):
            self.assertTrue(_is_image_only_pdf("mixed.pdf", pages="2"))
            self.assertFalse(_is_image_only_pdf("mixed.pdf"))

    def test_toc_splits_chapters_by_page(self):
        from wenyi_core.formats.ingest.pdf_babeldoc import _chapters_from_paragraphs

        paragraphs = [
            {
                "id": "5:0",
                "source": "Author bio text here.",
                "page": 5,
                "layout_label": "plain text",
            },
            {
                "id": "6:0",
                "source": "Brief contents line.",
                "page": 6,
                "layout_label": "plain text",
            },
            {
                "id": "14:0",
                "source": "Preface body paragraph.",
                "page": 14,
                "layout_label": "plain text",
            },
            {
                "id": "14:1",
                "source": "More preface text here.",
                "page": 14,
                "layout_label": "plain text",
            },
        ]
        starts = [(5, "About the Author"), (6, "Brief Contents"), (14, "Preface")]
        chapters = _chapters_from_paragraphs(paragraphs, book_title="Book", toc_starts=starts)
        self.assertEqual(
            [c.title for c in chapters], ["About the Author", "Brief Contents", "Preface"]
        )
        self.assertEqual([len(c.segments) for c in chapters], [1, 1, 2])
        self.assertEqual(chapters[2].segments[1].meta.get("babeldoc_id"), "14:1")

    def test_toc_chapter_starts_reads_weaver(self):
        from wenyi_core.formats.ingest.pdf_babeldoc import toc_chapter_starts

        pdf = Path("Molecular Biology (5th Ed) (Robert F. Weaver) (z.pdf")
        if not pdf.is_file():
            self.skipTest("Weaver sample PDF not present")
        starts = toc_chapter_starts(pdf)
        self.assertGreater(len(starts), 5)
        titles = [t for _p, t in starts]
        self.assertTrue(any("Preface" in t for t in titles))
        self.assertTrue(any("About the Author" in t for t in titles))
        # Preface bookmark should land on 0-based page 14 for this book.
        preface_pages = [p for p, t in starts if "Preface" in t]
        self.assertIn(14, preface_pages)


class tempfile_directory:
    def __enter__(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        return self._tmp.name

    def __exit__(self, *args):
        self._tmp.cleanup()


if __name__ == "__main__":
    unittest.main()

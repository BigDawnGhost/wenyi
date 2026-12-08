"""Source decoding ladder tests (audit A-6 / vision V3)."""

from __future__ import annotations

import codecs
import tempfile
import unittest
from pathlib import Path

from wenyi_core.formats.ingest.encoding import decode_source
from wenyi_core.formats.ingest.fb2_reader import peek_fb2_title, read_fb2, read_fb2_binaries
from wenyi_core.formats.ingest.text_reader import read_text
from wenyi_core.models import IngestError


class TestDecodeSource(unittest.TestCase):
    def test_utf8_passthrough(self):
        text, encoding = decode_source("第一章\n\n你好。".encode("utf-8"))
        self.assertEqual(encoding, "utf-8")
        self.assertIn("第一章", text)

    def test_utf8_bom_is_stripped(self):
        text, encoding = decode_source(b"\xef\xbb\xbf" + "标题".encode("utf-8"))
        self.assertEqual(encoding, "utf-8")
        self.assertEqual(text, "标题")

    def test_shift_jis_novel_decodes(self):
        # The audit A-6 sample: Shift-JIS Japanese text must not raise UnicodeDecodeError.
        sample = "第一章　序\n\nこれはシフトJISで書かれた日本語の小説です。囲碁の対局など。\n"
        text, encoding = decode_source(sample.encode("shift_jis"))
        self.assertEqual(encoding, "shift_jis")
        self.assertIn("シフトJIS", text)

    def test_gbk_text_decodes_as_cp936(self):
        sample = "第一章 开端\n\n这是用国标编码保存的中文段落。\n"
        text, encoding = decode_source(sample.encode("cp936"))
        self.assertEqual(encoding, "cp936")
        self.assertIn("第一章", text)

    def test_undecodable_bytes_raise_actionable_error(self):
        with self.assertRaises(IngestError) as caught:
            decode_source(b"\x91\xe6\x88\xea\xff\xfe\x81@\x00\x9d")
        self.assertIn("convert the file to UTF-8", str(caught.exception))

    def test_ambiguous_legacy_bytes_are_rejected_not_guessed(self):
        # Kanji-only byte sequences that decode differently under Shift-JIS and GBK with
        # no kana or CJK-majority signal must be rejected, not silently misread.
        data = "漢字".encode("shift_jis")
        decoded = {encoding: data.decode(encoding) for encoding in ("shift_jis", "cp936")}
        assert len(set(decoded.values())) == 2
        with self.assertRaises(IngestError) as caught:
            decode_source(data)
        self.assertIn("ambiguous", str(caught.exception))

    def test_utf32_boms_decode_cleanly_without_matching_utf16(self):
        sample = "第一章\n\n你好。"
        for bom, codec in (
            (codecs.BOM_UTF32_LE, "utf-32-le"),
            (codecs.BOM_UTF32_BE, "utf-32-be"),
        ):
            with self.subTest(codec=codec):
                text, encoding = decode_source(bom + sample.encode(codec))
                self.assertEqual(encoding, "utf-32")
                self.assertEqual(text, sample)
                self.assertNotIn("\x00", text)

    def test_utf16_boms_decode_cleanly(self):
        for bom, codec in (
            (codecs.BOM_UTF16_LE, "utf-16-le"),
            (codecs.BOM_UTF16_BE, "utf-16-be"),
        ):
            with self.subTest(codec=codec):
                text, encoding = decode_source(bom + "标题".encode(codec))
                self.assertEqual(encoding, "utf-16")
                self.assertEqual(text, "标题")

    def test_malformed_utf16_and_utf32_bom_bytes_raise_ingest_error(self):
        for payload in (
            codecs.BOM_UTF16_LE + b"\x00",
            codecs.BOM_UTF16_LE + b"\x00\xd8",
            codecs.BOM_UTF32_LE + b"\x01\x02",
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(IngestError) as caught:
                    decode_source(payload)
                self.assertIn("convert the file to UTF-8", str(caught.exception))


class TestTextReaderLegacyEncodings(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        import shutil

        shutil.rmtree(self.dir, ignore_errors=True)

    def test_read_text_accepts_shift_jis_file(self):
        path = self.dir / "novel.txt"
        path.write_bytes("第一章　序\n\nこれは日本語の本文です。\n".encode("shift_jis"))
        document = read_text(str(path), "ja", "zh")
        self.assertEqual(len(document.chapters), 1)
        sources = [segment.source for segment in document.chapters[0].segments]
        self.assertIn("これは日本語の本文です。", sources)

    def test_read_text_still_accepts_utf8_and_markdown(self):
        path = self.dir / "book.md"
        path.write_bytes("# Title\n\nBody text.\n".encode("utf-8"))
        document = read_text(str(path), "en", "zh")
        self.assertEqual(document.chapters[0].title, "Title")

    def test_native_text_keeps_python_line_and_section_boundaries(self):
        path = self.dir / "book.md"
        path.write_bytes(
            " Preface  \r\ncontinued\u2028\r\n## A\u0085One\u2029Two\u001e\t\n終章\n".encode(
                "utf-8"
            )
        )
        document = read_text(str(path), "en", "zh")
        self.assertEqual(
            [chapter.title for chapter in document.chapters],
            ["book", "A", "終章"],
        )
        self.assertEqual(
            [chapter.meta["heading_level"] for chapter in document.chapters],
            [1, 2, 1],
        )
        self.assertEqual(
            [[segment.source for segment in chapter.segments] for chapter in document.chapters],
            [[" Preface  \ncontinued"], ["A", "One\nTwo\n\t"], ["終章"]],
        )


def test_fb2_ignores_xml_comments_inside_titles_and_binaries(tmp_path):
    path = tmp_path / "book.fb2"
    path.write_text(
        "<FictionBook><description><title-info>"
        "<book-title><!-- ignored -->A<!-- ignored --> B</book-title>"
        "</title-info></description><body><section><p>Body</p></section></body>"
        '<binary id="cover" content-type="image/png">Y292<!-- ignored -->ZXI=</binary>'
        "</FictionBook>",
        encoding="utf-8",
    )

    assert peek_fb2_title(str(path)) == read_fb2(str(path), "en", "zh").title == "A B"
    assert read_fb2_binaries(str(path)) == {"cover": ("image/png", b"cover")}


if __name__ == "__main__":
    unittest.main()

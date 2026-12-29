"""Built-in formats exchange only units with the engine and lose nothing on the way."""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from docx import Document as WordDocument
from wenyi_core import Aligner, Project, RichText, Translator, read, write
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.pipeline import Orchestrator

from tests.engine_books import locate, member, write_book
from tests.engine_fixtures import ScriptedModel, focused


@pytest.fixture
def epub(tmp_path) -> Path:
    return write_book(tmp_path / "book.epub")


def translate(project: Project, model: ScriptedModel) -> None:
    """The same loop the subtitle and game examples use."""
    translator, aligner = Translator(model, "en", "zh"), Aligner(model, "en", "zh")
    for batch in project.pending("translate"):
        batch.save(aligner.align(batch, translator.translate(batch, context=batch.recent())))


def test_epub_units_describe_text_without_exposing_markup(epub):
    units = read(epub)
    assert [(unit.group, unit.role, str(unit.text)) for unit in units] == [
        ("chapter 0", "title", "One"),
        ("chapter 0", "body", "She saw it."),
        ("chapter 0", "body", "Let be the second page positive."),
        ("chapter 0", "body", "whole link"),
        ("chapter 1", "title", "Two"),
        ("chapter 1", "body", "Second."),
        ("chapter 1", "note", "A note."),
        ("titles", "title", "Part Two: Return"),
        ("titles", "title", "The Lighthouse"),
        ("titles", "title", "Sea stories"),
    ]
    note, formula, image = (unit.text for unit in units[1:4])
    assert note.placeholders[0].hint == "A note."
    assert note.placeholders[0].data == {"kind": "noteref", "href": "2.xhtml#n1"}
    assert formula.placeholders[0].data == {"kind": "math"}
    assert "<mi>x</mi>" in formula.placeholders[0].hint
    assert formula.text[formula.spans[0].start : formula.spans[0].end] == "the second page"
    assert (image.spans[0].start, image.spans[0].end) == (0, len(image.text))
    assert units[2].meta == {"chapter": 0, "chapter_title": "One", "segment": 2}


def test_epub_round_trip_restores_notes_formulas_images_links_and_titles(epub, tmp_path):
    model = ScriptedModel(locate=locate)
    out = tmp_path / "book.zh.epub"
    with Project(tmp_path / "p.wenyi", read(epub)) as project:
        translate(project, model)
        write(project.units(), out, original=epub, target="zh")
    first, second, nav, package = (
        member(out, name) for name in ("1.xhtml", "2.xhtml", "nav.xhtml", "c.opf")
    )
    assert re.search(r'<p>译She saw <a [^>]*href="2.xhtml#n1"[^>]*>1</a> ?it\.</p>', first)
    assert re.search(
        r'<p>译Let <math.*<mi>x</mi></math> ?be <a href="2.xhtml">the second page</a> positive',
        first,
    )
    assert '<a href="2.xhtml">译whole link</a>' in first and '<img alt="pic" src="i.png"/>' in first
    assert "<h1>译Two</h1>" in second
    assert "译Part Two: Return" in nav and "译One" in nav
    assert "译The Lighthouse" in package and "译Sea stories" in package
    assert "Wenyi" not in package + first  # A library does not sign its user's work.
    # One request per chapter and one for the titles, plus one for the note. The scripted
    # translation keeps the words of the link, so finding it needs none.
    assert len(model.bodies) == 3
    assert len(model.requests) == 4


def test_epub_output_is_identical_to_the_book_workflow(epub, tmp_path):
    """The public pieces are the official ones: same translations, same file."""

    def answer(messages, operation: str, json_mode: bool) -> str:
        if operation == "translation.title":
            titles = re.findall(r"^\[\d+\] (.*)$", messages[-1]["content"], flags=re.M)
            return json.dumps({"titles": [f"译{title}" for title in titles]})
        if operation in {"translation.body", "annotation.align"}:
            return model.complete(messages, operation=operation)
        return "{}"

    model = ScriptedModel(locate=locate)
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "paths": {"state_dir": str(tmp_path / "state")},
            "pipeline": {"review": False, "polish": False, "book_understanding": False},
            "output": {"about_page": False},
        }
    )
    official = tmp_path / "official.epub"
    Orchestrator(config, client=FakeClient(answer)).run_all(str(epub), out_path=str(official))

    ours = tmp_path / "ours.epub"
    with Project(tmp_path / "p.wenyi", read(epub)) as project:
        translate(project, ScriptedModel(locate=locate))
        write(project.units(), ours, original=epub, target="zh", source="en")
    with zipfile.ZipFile(official) as expected, zipfile.ZipFile(ours) as actual:
        assert actual.namelist() == expected.namelist()
        for name in expected.namelist():
            assert actual.read(name) == expected.read(name), name


@pytest.mark.parametrize("extension", ["docx", "html", "txt", "md"])
def test_one_source_can_be_written_as_every_text_format(epub, tmp_path, extension):
    units = [replace(unit, target=f"译{unit.text.text}".replace("￼", "")) for unit in read(epub)]
    out = tmp_path / f"out.{extension}"
    write(units, out, original=epub, target="zh")
    if extension == "docx":
        text = "\n".join(paragraph.text for paragraph in WordDocument(str(out)).paragraphs)
    else:
        text = out.read_text(encoding="utf-8")
    assert "译One" in text and "译A note." in text and "Second." in text


def test_excluded_and_untranslated_units_keep_their_source(epub, tmp_path):
    units = [unit for unit in read(epub) if unit.meta.get("chapter") != 1]
    units = [
        replace(unit, target="译") if str(unit.text) == "She saw it." else unit for unit in units
    ]
    out = tmp_path / "out.epub"
    write(units, out, original=epub, target="zh")
    assert "<p>Second.</p>" in member(out, "2.xhtml")
    assert "<h1>One</h1>" in member(out, "1.xhtml")


def test_unresolved_items_use_the_format_fallback(epub, tmp_path, caplog):
    units = [replace(unit, target="译文") for unit in read(epub)]
    out = tmp_path / "out.epub"
    write(units, out, original=epub, target="zh")
    page = member(out, "1.xhtml")
    assert re.search(r"<p>译文<a [^>]*href=\"2.xhtml#n1\"[^>]*>1</a></p>", page)
    assert "<math" not in page
    assert "Omitting protected object" in caplog.text


def test_empty_translation_of_an_annotated_paragraph_is_written(epub, tmp_path):
    units = [replace(unit, target="") for unit in read(epub)]
    write(units, tmp_path / "out.epub", original=epub, target="zh")
    assert "She saw" in member(tmp_path / "out.epub", "1.xhtml")


def test_bilingual_output_labels_the_source_language(epub, tmp_path):
    units = [replace(unit, target="译") for unit in read(epub)]
    out = tmp_path / "out.epub"
    with pytest.raises(ValueError, match="pass source"):
        write(units, out, original=epub, target="zh", bilingual=True)
    write(units, out, original=epub, target="zh", source="en", bilingual=True, source_first=True)
    page = member(out, "2.xhtml")
    assert page.index("Second.") < page.index("<p>译")
    assert 'lang="en"' in page


def test_word_styles_follow_their_words(tmp_path):
    path, out = tmp_path / "in.docx", tmp_path / "out.docx"
    document = WordDocument()
    paragraph = document.add_paragraph("She ")
    paragraph.add_run("really").italic = True
    paragraph.add_run(" saw ")
    paragraph.add_run("it").bold = True
    document.add_paragraph().add_run("All bold.").bold = True
    document.save(str(path))

    units = read(path)
    assert [len(unit.text.spans) for unit in units] == [2, 0]
    model = ScriptedModel(
        lambda text: {"She really saw it": "它她真的看见了。"}.get(text, "全部加粗。"),
        lambda payload: {
            "really": {"target_quote": "真的", "context": "她真的"},
            "it": {"target_quote": "它", "context": "它她"},
        }[focused(payload)],
    )
    with Project(tmp_path / "p.wenyi", units) as project:
        translate(project, model)
        write(project.units(), out, original=path, target="zh")
    first, second = WordDocument(str(out)).paragraphs[-2:]
    assert first.text == "它她真的看见了。"
    assert [run.text for run in first.runs if run.italic] == ["真的"]
    assert [run.text for run in first.runs if run.bold] == ["它"]
    assert all(run.bold for run in second.runs)


@pytest.mark.parametrize(
    "name, content, expected",
    [
        ("a.txt", "Chapter text.\n\nMore.", ["Chapter text.", "More."]),
        ("a.md", "# One\n\nText.", ["One", "Text."]),
        (
            "a.html",
            '<html><body><h1>One</h1><p>So <em>very</em> far <img src="i.png" alt="pic"/></p></body></html>',
            ["One", "So very far", "pic"],
        ),
        (
            "a.fb2",
            '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description/>'
            "<body><section><title><p>One</p></title><p>Text.</p></section></body></FictionBook>",
            ["One", "Text."],
        ),
    ],
)
def test_other_sources_round_trip(tmp_path, name, content, expected):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    units = read(path)
    assert [str(unit.text) for unit in units] == expected
    out = tmp_path / ("out.epub" if name.endswith("fb2") else f"out{path.suffix}")
    write([replace(u, target=f"译{u.text}") for u in units], out, original=path, target="zh")
    if out.suffix == ".epub":
        with zipfile.ZipFile(out) as archive:
            text = "".join(
                archive.read(item).decode() for item in archive.namelist() if item.endswith("xhtml")
            )
    else:
        text = out.read_text(encoding="utf-8")
    assert all(f"译{item}" in text for item in expected)


def test_alternative_text_is_not_prose_and_file_names_are_not_titles(tmp_path):
    path = tmp_path / "a.html"
    path.write_text('<html><body><p>Hi.</p><img src="i.png" alt="pic"/></body></html>')
    assert [(unit.role, str(unit.text)) for unit in read(path)] == [
        ("body", "Hi."),
        ("attribute", "pic"),
    ]


def test_mismatched_files_and_unsupported_formats_are_refused(epub, tmp_path):
    units = read(epub)
    other = tmp_path / "other.txt"
    other.write_text("Something else.", encoding="utf-8")
    out = tmp_path / "out.epub"
    with pytest.raises(ValueError, match="does not contain this unit"):
        write(units, out, original=other, target="zh")
    with pytest.raises(ValueError, match="source file"):
        write(units, epub, original=epub, target="zh")
    with pytest.raises(ValueError, match="Cannot write .pdf"):
        write(units, tmp_path / "out.pdf", original=epub, target="zh")
    with pytest.raises(ValueError, match="cache="):
        read(tmp_path / "in.pdf")
    assert not out.exists()
    assert zipfile.is_zipfile(epub)


def test_pdf_is_converted_once_and_written_as_a_book(epub, tmp_path, monkeypatch):
    conversions = []

    def convert(path, destination, **options):
        conversions.append(path)
        Path(destination).write_bytes(epub.read_bytes())

    monkeypatch.setattr("wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub", convert)
    monkeypatch.setenv("MINERU_API_KEY", "test-only")
    path, out, cache = tmp_path / "book.pdf", tmp_path / "out.epub", tmp_path / "converted"
    path.write_bytes(b"%PDF-1.4 stand-in")
    with Project(tmp_path / "p.wenyi", read(path, cache=cache)) as project:
        translate(project, ScriptedModel(locate=locate))
        write(project.units(), out, original=path, target="zh", cache=cache)
    assert len(conversions) == 1
    assert "译Let <math" in member(out, "1.xhtml")
    assert "译Part Two: Return" in member(out, "nav.xhtml")


def test_writing_leaves_nothing_but_the_output(epub, tmp_path):
    folder = tmp_path / "result"
    folder.mkdir()
    write(
        [replace(unit, target=RichText("译")) for unit in read(epub)],
        folder / "out.epub",
        original=epub,
        target="zh",
    )
    assert [path.name for path in folder.iterdir()] == ["out.epub"]

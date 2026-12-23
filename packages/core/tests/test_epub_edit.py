"""An edit replaces ranges of the source, so markup that nobody edited stays as written."""

import warnings
from zipfile import ZipFile

import pytest
from wenyi_core.formats.edit.epub import inspect_epub, patch_members, render_epub

from tests.engine_books import write_book

PAGE = "a.xhtml"
XHTML = (
    "<?xml version='1.0' encoding='utf-8' ?>\r\n"
    '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN"\r\n'
    '  "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd" [<!ENTITY shop "A &amp; B">]>\r\n'
    "<html xmlns='http://www.w3.org/1999/xhtml'  ><head><title>T&nbsp;1</title></head>\r\n"
    "<body><!-- a > b --><p id = 'x' title='&shop;&nbsp;\"'>One&nbsp;two<br/>three &#8212; four</p>\r\n"
    "<p><a class='l'  href='b.xhtml#y'>Go</a>\r\n on</p><p/><![CDATA[<raw>&]]></body></html>\r\n"
)


def _book(path, page, contents=None):
    """Replace a page, and optionally the directory, of a small valid book."""
    source = write_book(path / "base.epub", {PAGE: "", "b.xhtml": '<p id="y">B</p>'})
    book = path / "book.epub"
    changed = {PAGE: page} | ({"nav.xhtml": contents} if contents else {})
    with ZipFile(source) as old, ZipFile(book, "w") as new:
        for name in old.namelist():
            new.writestr(name, changed.get(name, old.read(name)))
    return str(book)


def _edit(book, field, expected, value):
    [node] = [n for n in inspect_epub(book, PAGE)["nodes"] if n[field] == expected]
    operation = {"resource": PAGE, "node": node["node"], "field": field}
    return operation | {"expected": expected, "value": value}


@pytest.mark.parametrize("signature", [b"", b"\xef\xbb\xbf"])
def test_field_edits_keep_every_other_byte(tmp_path, signature):
    book = _book(tmp_path, signature + XHTML.encode())
    edits = [
        _edit(book, "tail", "three \u2014 four", "3 < 4 & 5"),
        _edit(book, "text", "Go", "\u524d\u5f80"),
        _edit(book, "href", "b.xhtml#y", "b.xhtml?a='1'&b"),
    ]
    expected = (
        XHTML.replace("three &#8212; four", "3 &lt; 4 &amp; 5")
        .replace("Go", "\u524d\u5f80")
        .replace("b.xhtml#y", "b.xhtml?a=&#39;1&#39;&amp;b")
    )
    assert patch_members(book, edits) == {PAGE: signature + expected.encode()}


@pytest.mark.parametrize(
    "label,encoding,signature", [("gb2312", "gb18030", b""), ("UTF-16", "utf-16-le", b"\xff\xfe")]
)
def test_an_edited_member_in_another_encoding_becomes_utf8(tmp_path, label, encoding, signature):
    page = (
        f'<?xml version="1.0" encoding="{label}"?>\n<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>t</title></head><body><p>\u706f\u5854</p></body></html>"
    )
    book = _book(tmp_path, signature + page.encode(encoding))
    members = patch_members(book, [_edit(book, "text", "\u706f\u5854", "\u6d77\u2014\u706f")])
    expected = page.replace(label, "UTF-8").replace("\u706f\u5854", "\u6d77\u2014\u706f")
    assert members == {PAGE: expected.encode()}


@pytest.mark.parametrize(
    "body",
    [
        "<p>One</b>",
        "<p>&nbsp;</p>",
        "<p>&#0000038;amp;</p>",
        "<p>One</p>" + "<i>" * 300 + "</i>" * 300,
    ],
    ids=["unclosed", "undefined-entity", "reserved-reference", "too-deep"],
)
def test_unsafe_markup_is_reported_and_never_edited(tmp_path, body):
    page = f'<html xmlns="http://www.w3.org/1999/xhtml"><head/><body>{body}</body></html>'
    book = _book(tmp_path, page)
    assert {"resource": PAGE, "issue": "invalid_xml"} in inspect_epub(book)["issues"]
    edit = {"resource": PAGE, "node": 0, "field": "text", "expected": "One", "value": "Two"}
    with pytest.raises(ValueError, match=f"Invalid XML in {PAGE}"):
        patch_members(book, [edit])


def test_contents_entries_that_are_not_edited_keep_their_markup(tmp_path):
    # A second prefix for the same namespace must not rename elements: readers look for `li`.
    kept = "<li\tclass='k'><a href='a.xhtml'>A&nbsp;<h:i>1</h:i></a></li>\r\n"
    contents = (
        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "xhtml11.dtd">\r\n'
        "<html xmlns='http://www.w3.org/1999/xhtml' xmlns:h='http://www.w3.org/1999/xhtml'"
        " xmlns:epub='http://www.idpf.org/2007/ops'><head><title>t</title></head><body>"
        f"<nav epub:type='toc'><ol>\r\n{kept}<li><a href='b.xhtml'>B</a></li></ol></nav></body></html>"
    )
    page = '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body><p>One</p></body></html>'
    book = _book(tmp_path, page, contents)
    entry = inspect_epub(book)["navigation"][1]["entry_id"]
    edit = {"op": "toc.update", "entry_id": entry, "title": "Beta & co"}
    expected = contents.replace(">B<", ">Beta &amp; co<")
    assert patch_members(book, [edit]) == {"nav.xhtml": expected.encode()}


def test_repeated_member_names_are_refused(tmp_path):
    book = _book(tmp_path, XHTML)
    with warnings.catch_warnings(), ZipFile(book, "a") as archive:
        warnings.simplefilter("ignore")
        archive.writestr(PAGE, XHTML)
    with pytest.raises(ValueError, match="Duplicate EPUB archive members"):
        inspect_epub(book)


def test_rendering_adds_members_and_leaves_the_original_alone(tmp_path):
    book = _book(tmp_path, XHTML)
    before = (tmp_path / "book.epub").read_bytes()
    out = render_epub(book, {PAGE: b"<x/>", "new/c.txt": b"c"}, str(tmp_path / "out.epub"))
    with ZipFile(book) as old, ZipFile(out) as new:
        assert new.namelist() == [*old.namelist(), "new/c.txt"]
        assert new.read(PAGE) == b"<x/>" and new.read("new/c.txt") == b"c"
        assert new.read("i.png") == old.read("i.png")
    assert (tmp_path / "book.epub").read_bytes() == before
    with pytest.raises(ValueError):
        render_epub(book, {"../c.txt": b"c"}, str(tmp_path / "bad.epub"))
    assert not (tmp_path / "bad.epub").exists()

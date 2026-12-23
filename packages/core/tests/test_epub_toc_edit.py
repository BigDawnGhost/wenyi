"""Source-level navigation transactions, including full-tree replacement."""

from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from wenyi_core.editing import SourcePlan
from wenyi_core.editing.source import SourceRevisions
from wenyi_core.formats.edit.epub import inspect_epub
from wenyi_core.formats.ingest.epub_reader import read_epub

NAV = "OPS/Navigation/nav.xhtml"
NCX = "OPS/book.ncx"
BODY = "OPS/Text/a b.xhtml"
END = "OPS/Text/end.xhtml"
CHAPTER = {"title": "A & B", "resource_href": BODY, "fragment": "一"}
APPENDIX = {"title": "Appendix", "resource_href": END}
OUTLINE = [
    {
        "title": "Book <I>",
        "resource_href": BODY,
        "children": [CHAPTER, {"title": "II", "resource_href": BODY, "fragment": "two"}],
    },
    APPENDIX,
]


def _book(tmp_path, *, version="3.0", nav=True, ncx=True, divergent=False):
    path = tmp_path / "source.epub"
    with ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr(
            "META-INF/container.xml", '<container><rootfile full-path="OPS/book.opf"/></container>'
        )
        items = ""
        if nav:
            items += '<item id="nav" href="Navigation/nav.xhtml" properties="nav" media-type="application/xhtml+xml"/>'
            z.writestr(
                NAV,
                """<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
                <head><title>Contents</title></head><body>
                <nav epub:type="landmarks"><ol><li><a href="../Text/a%20b.xhtml">Cover</a></li></ol></nav>
                <nav epub:type="toc"><h1>Contents</h1><ol class="list">
                <li id="last"><a href="../Text/end.xhtml"><em>Afterword</em></a></li></ol></nav>
                <nav epub:type="page-list"><ol><li><a href="../Text/end.xhtml">23</a></li></ol></nav>
                </body></html>""",
            )
        if ncx:
            items += '<item id="ncx" href="book.ncx" media-type="application/x-dtbncx+xml"/>'
            href = "Text/a%20b.xhtml" if divergent else "Text/end.xhtml"
            z.writestr(
                NCX,
                f"""<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/">
                <head><meta name="dtb:depth" content="1"/><meta name="dtb:uid" content="uid"/></head>
                <docTitle><text>Test</text></docTitle><navMap>
                <navPoint id="wenyi-nav-1" playOrder="1"><navLabel><text>End</text></navLabel>
                <content src="{href}"/></navPoint></navMap></ncx>""",
            )
        toc_attr = 'toc="ncx"' if ncx else ""
        z.writestr(
            "OPS/book.opf",
            f"""<package version="{version}" xmlns="http://www.idpf.org/2007/opf" unique-identifier="id">
            <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
            <dc:identifier id="id">uid</dc:identifier><dc:title>Test</dc:title></metadata>
            <manifest>{items}<item id="body" href="Text/a%20b.xhtml" media-type="application/xhtml+xml"/>
            <item id="end" href="Text/end.xhtml" media-type="application/xhtml+xml"/></manifest>
            <spine {toc_attr} page-progression-direction="rtl"><itemref idref="body"/><itemref idref="end"/></spine>
            </package>""",
        )
        z.writestr(
            BODY, '<html><body><h2 id="一">A</h2><p>Hello</p><h2 id="two">B</h2></body></html>'
        )
        z.writestr(END, "<html><body><p>End</p></body></html>")
    return SourceRevisions(str(path), str(tmp_path / "state"))


def _plan(source, *edits, base=0):
    return SourcePlan.model_validate(
        {
            "version": 1,
            "source_sha256": source.digest,
            "base_revision": base,
            "base_digest": source.fingerprint(base),
            "summary": "Edit contents",
            "operations": list(edits),
        }
    )


@pytest.mark.parametrize("nav,ncx", [(True, True), (False, True), (True, False)])
def test_replace_exact_tree_and_reopen_historical_editions(tmp_path, nav, ncx):
    source = _book(tmp_path, nav=nav, ncx=ncx, divergent=True)
    original = Path(source.source).read_bytes()
    plan = _plan(source, {"op": "toc.replace", "entries": OUTLINE})
    preview = source.apply(plan, dry_run=True)
    assert len(source.history()) == 1
    assert not preview["remaining_issues"]
    assert len(preview["chapters"]) == 2
    result = source.apply(plan, dry_run=False)
    assert result["navigation"] == preview["navigation"]
    assert set(result["members"]) == ({NAV} if nav else set()) | ({NCX} if ncx else set())
    assert [e["title"] for e in result["navigation"]] == ["Book <I>", "A & B", "II", "Appendix"] * (
        nav + ncx
    )
    source.restore(0, 1)
    assert source.inspect(0)["navigation"] == preview["navigation_before"]
    out = source.export(1, str(tmp_path / "repaired.epub"))["output"]
    assert inspect_epub(out)["navigation"] == result["navigation"]
    assert Path(source.source).read_bytes() == original
    assert [ch.title for ch in read_epub(out, "en", "zh").chapters] == ["Book <I>", "Appendix"]
    with ZipFile(out) as z, ZipFile(source.source) as old:
        for name in old.namelist():
            if name not in result["members"]:
                assert z.read(name) == old.read(name)
        if nav:
            html = ET.fromstring(z.read(NAV))
            landmarks, toc, pages = html.findall(".//{*}nav")
            assert landmarks.findtext(".//{*}a") == "Cover" and pages.findtext(".//{*}a") == "23"
            assert toc.findall("{*}ol")[0].get("class") == "list"
            assert toc.findall(".//{*}a")[1].get("href") == "../Text/a%20b.xhtml#%E4%B8%80"
        if ncx:
            doc = ET.fromstring(z.read(NCX))
            points = doc.findall(".//{*}navPoint")
            assert [n.get("playOrder") for n in points] == ["1", "2", "3", "4"]
            assert len({n.get("id") for n in points}) == 4
            assert points[1].findall("{*}content")[0].get("src") == "Text/a%20b.xhtml#%E4%B8%80"
            metadata = {m.get("name"): m.get("content") for m in doc.findall("{*}head/{*}meta")}
            assert metadata["dtb:depth"] == "2"
            assert metadata["dtb:uid"] == "uid"


def test_move_subtree_keeps_ids_and_format_specific_labels(tmp_path):
    source = _book(tmp_path)
    first = _plan(source, {"op": "toc.insert", "entry": OUTLINE[0], "index": 0})
    inserted = source.apply(first, dry_run=False)["navigation"]
    assert [n["title"] for n in inserted if n["resource_href"] == END] == ["Afterword", "End"]
    ncx_ids = [n["node_id"] for n in inserted if n["kind"] == "ncx"]
    assert len(set(ncx_ids)) == 4 and ncx_ids[-1] == "wenyi-nav-1"
    move = _plan(
        source,
        {"op": "toc.move", "entry_id": f"{NCX}:0", "parent_id": f"{NAV}:3"},
        {"op": "toc.update", "entry_id": f"{NAV}:3", "title": "Final"},
        base=1,
    )
    moved = source.apply(move, dry_run=False)["navigation"]
    assert [n["depth"] for n in moved] == [0, 1, 2, 2] * 2
    assert [n["title"] for n in moved] == ["Final", "Book <I>", "A & B", "II"] * 2
    assert {n["node_id"] for n in moved if n["kind"] == "ncx"} == set(ncx_ids)
    out = source.export(2, str(tmp_path / "nested.epub"))["output"]
    with ZipFile(out) as z:
        assert ET.fromstring(z.read(NAV)).findtext(".//{*}em") == "Final"
    remove = _plan(source, {"op": "toc.remove", "entry_id": f"{NAV}:1", "subtree": True}, base=2)
    assert [n["title"] for n in source.apply(remove, dry_run=False)["navigation"]] == ["Final"] * 2


@pytest.mark.parametrize(
    "edit, message",
    [
        ({"op": "toc.remove", "entry_id": f"{NAV}:0"}, "non-leaf"),
        ({"op": "toc.move", "entry_id": f"{NAV}:0", "parent_id": f"{NCX}:2"}, "descendants"),
        ({"op": "toc.move", "entry_id": f"{NAV}:3", "parent_id": None, "index": 4}, "index"),
        ({"op": "toc.remove", "entry_id": f"{NAV}:99"}, "Unknown"),
        ({"op": "toc.insert", "entry": {**CHAPTER, "fragment": "missing"}}, "broken internal"),
        ({"op": "toc.insert", "entry": {**CHAPTER, "resource_href": "../other"}}, "spine"),
        (
            {"op": "toc.update", "entry_id": f"{NAV}:2", "resource_href": "https://example.org"},
            "spine",
        ),
    ],
)
def test_reject_invalid_edits_without_partial_publication(tmp_path, edit, message):
    source = _book(tmp_path)
    source.apply(_plan(source, {"op": "toc.replace", "entries": OUTLINE}), dry_run=False)
    before = source.history()
    valid = {"op": "toc.update", "entry_id": f"{NAV}:0", "title": "New name"}
    with pytest.raises(ValueError, match=message):
        source.apply(_plan(source, valid, edit, base=1), dry_run=False)
    assert source.history() == before
    assert source.inspect(1)["navigation"][0]["title"] == "Book <I>"


def test_refuse_ambiguous_pairing_and_overlapping_edits(tmp_path):
    source = _book(tmp_path, divergent=True)
    add = {"op": "toc.insert", "entry": APPENDIX}
    with pytest.raises(ValueError, match="disagree"):
        source.apply(_plan(source, add), dry_run=True)
    with pytest.raises(ValueError, match="cannot be combined"):
        _plan(source, add, {"op": "toc.replace", "entries": OUTLINE})
    with pytest.raises(ValueError, match="separate revision"):
        source.apply(
            _plan(
                source,
                add,
                {"resource": NAV, "node": 1, "field": "text", "expected": "old", "value": "new"},
            ),
            dry_run=False,
        )
    assert len(source.history()) == 1


@pytest.mark.parametrize("version,kinds", [("2.0", {"ncx"}), ("3.0", {"nav", "ncx"})])
def test_create_missing_navigation_on_explicit_replacement(tmp_path, version, kinds):
    source = _book(tmp_path, version=version, nav=False, ncx=False)
    result = source.apply(_plan(source, {"op": "toc.replace", "entries": OUTLINE}), dry_run=False)
    assert {n["kind"] for n in result["navigation"]} == kinds
    assert result["navigation_before"] == []
    out = source.export(1, str(tmp_path / "new.epub"))["output"]
    assert inspect_epub(out)["navigation"] == result["navigation"]
    assert inspect_epub(out)["spine"] == inspect_epub(source.source)["spine"]
    source.restore(0, 1)
    restored = source.export(2, str(tmp_path / "restored.epub"))["output"]
    assert Path(restored).read_bytes() == Path(source.source).read_bytes()


def test_reopen_generated_members_for_followup_edits(tmp_path):
    source = _book(tmp_path, nav=False, ncx=False)
    result = source.apply(_plan(source, {"op": "toc.replace", "entries": OUTLINE}), dry_run=False)
    first = result["navigation"][0]
    update = {"op": "toc.update", "entry_id": first["entry_id"], "title": "New title"}
    changed = source.apply(_plan(source, update, base=1), dry_run=False)
    assert len(changed["members"]) == 2
    assert all(
        row["title"] == "New title" for row in changed["navigation"] if row["node_index"] == 0
    )
    assert source.inspect(1)["navigation"][0]["title"] == "Book <I>"


def test_complete_contents_from_single_end_entry(tmp_path):
    """Use observed page paths, not a fixed offset between chapter numbers and filenames."""
    original = _book(tmp_path)
    book = tmp_path / "numbered.epub"
    chapters = []
    spine = []
    manifest = []
    with ZipFile(original.source) as source, ZipFile(book, "w") as archive:
        for name in ("mimetype", NAV, NCX, END, "META-INF/container.xml"):
            archive.writestr(name, source.read(name))
        for n in range(1, 45):
            name = f"Text/part-{len(spine)}.xhtml"
            chapters.append({"title": f"第{n}章", "resource_href": f"OPS/{name}"})
            tag = "p" if n == 42 else "h2"
            archive.writestr(
                f"OPS/{name}", f"<html><body><{tag}>{n}</{tag}><p>Text</p></body></html>"
            )
            manifest.append(f'<item id="s{n}" href="{name}" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="s{n}"/>')
            if n == 33:
                manifest.append(
                    '<item id="extra" href="extra.xhtml" media-type="application/xhtml+xml"/>'
                )
                spine.append('<itemref idref="extra"/>')
                archive.writestr("OPS/extra.xhtml", "<html><body><p>Continued</p></body></html>")
        package = ET.fromstring(source.read("OPS/book.opf"))
        for section, items in [("manifest", manifest), ("spine", spine)]:
            parent = package.findall("{*}" + section)[0]
            parent.remove(
                next(n for n in parent if n.get("id") == "body" or n.get("idref") == "body")
            )
            for index, item in enumerate(items):
                el = ET.fromstring(item)
                el.tag = "{http://www.idpf.org/2007/opf}" + el.tag
                parent.insert(index, el)
        archive.writestr("OPS/book.opf", ET.tostring(package))
    source = SourceRevisions(str(book), str(tmp_path / "state"))
    edits = [{"op": "toc.insert", "index": i, "entry": entry} for i, entry in enumerate(chapters)]
    result = source.apply(_plan(source, *edits), dry_run=False)
    # The synthetic title page was removed, leaving a pre-existing broken landmark.
    # It is not part of the contents list; keep it visible without changing it.
    assert [i["href"] for i in result["remaining_issues"]] == ["../Text/a%20b.xhtml"]
    assert len(result["navigation_before"]) == 2
    assert len(result["navigation"]) == 90
    assert len(result["chapters"]) == 45
    out = source.export(1, str(tmp_path / "output.epub"))["output"]
    document = read_epub(out, "ja", "zh")
    assert [c.title for c in document.chapters[:-1]] == [r["title"] for r in chapters]
    assert document.chapters[32].segments[-1].source == "Continued"
    assert document.chapters[41].segments[0].source == "42"
    with ZipFile(out) as result_zip, ZipFile(book) as original_zip:
        assert {
            k for k in original_zip.namelist() if original_zip.read(k) != result_zip.read(k)
        } == {NAV, NCX}

"""Public API checks for exact source edits and pinned translation workspaces."""

import json
import re
from pathlib import Path
from zipfile import ZipFile

import pytest
import wenyi_core as wy
from wenyi_core.formats.ingest.epub_reader import read_epub
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.storage.run_store import translation_run_dir
from wenyi_core.storage.workspace import WorkspaceStorage

from tests.engine_books import BookModel, member, write_book


def test_seventy_hits_two_exceptions_and_a_reversible_export(tmp_path):
    body = (
        '<h1 id="opening"><span>3</span><span>9</span><br/>没有个性的人</h1>'
        "<p>谈论<em>个</em>性。</p><p>一个性欲者。</p><p>是个性喜独处的人。</p>"
        + "<p>个性</p>" * 65
        + "<script>个性</script>"
    )
    source = write_book(tmp_path / "test.epub", {"c.xhtml": body}, {"c.xhtml": "个性"})
    original = source.read_bytes()
    book = wy.Epub.open(source, state_dir=tmp_path / "state")
    assert book.title == "The Lighthouse" and book.language == "en"
    editor = book.editor()
    assert isinstance(editor, wy.Editor)
    assert book.spine[0].headings[0].text.text == "39\n没有个性的人"
    assert book.toc[0].page is book.spine[0]
    hits = list(editor.search("个性"))
    assert len(hits) == 70
    edits = editor.edit()
    for hit in hits:
        if not hit.after.startswith(("欲者", "喜独处")):
            edits.replace(hit, "特性")
    assert len(edits.preview()) == 68
    with pytest.raises(ValueError, match="allow_body.*谈论个性(.*\n)+.*and 56 more units"):
        book.edit(edits)
    plan = book.edit(edits, allow_body=True)
    assert any(op["field"] == "tail" for op in plan.preview()["operations"])
    assert len(book.history()) == 1
    revised = book.load_plan(plan.to_json()).commit("Names")
    assert [m.after for m in revised.editor().search("个性")] == ["欲者。", "喜独处的人。"]
    assert len(list(revised.editor().search("特性"))) == 68
    assert revised.verify()["verified"]
    out = revised.export(source)
    assert out != source and revised.verify(out)["verified"]
    assert not revised.verify(source)["verified"]
    xml = member(out, "c.xhtml")
    assert "<em>特</em>性" in xml and "<script>个性</script>" in xml
    diff = revised.diff(book)
    assert not diff["structural_members"] and not diff["anchors_removed"]
    assert diff["changes"] == wy.Epub.compare(source, out)["changes"]
    with pytest.raises(ValueError, match="revision"):
        plan.commit()
    with pytest.raises(ValueError, match="another"):
        revised.edit(edits)
    reopened = wy.Epub.open(source, state_dir=tmp_path / "state")
    assert reopened.revision == 1
    restored = reopened.restore(0)
    assert restored.export(tmp_path / "restored.epub").read_bytes() == original
    assert source.read_bytes() == original and restored.at(1).verify(out)["verified"]


def test_same_text_has_independent_locations_and_ambiguous_writes_stop(tmp_path):
    body = '<h1 id="a">One</h1><p><b>O</b>ne</p><p>First<br/>Last</p>'
    source = write_book(tmp_path / "test.epub", {"c.xhtml": body}, {"c.xhtml": "One"})
    book = wy.Epub.open(source)
    heading, paragraph, nav = book.editor().search("One")
    assert len({hit.unit.id for hit in (heading, paragraph, nav)}) == 3
    unsafe = book.editor().edit()
    unsafe.replace(paragraph, "Much longer")
    with pytest.raises(ValueError, match="markup"):
        book.edit(unsafe, allow_body=True)
    unsafe = book.editor().edit()
    unsafe.replace(next(book.editor().search("First\nLast")), "First Last")
    with pytest.raises(ValueError, match="line break"):
        book.edit(unsafe, allow_body=True)
    changes = book.editor().edit()
    changes.replace(heading, "First")
    result = book.edit(changes).commit()
    assert [hit.unit.role for hit in result.editor().search("One")] == ["body", "navigation"]
    assert not (tmp_path / "state").exists()


RUBY = (
    "「<ruby>小鳥遊<rt>たかなし</rt></ruby>先輩、<ruby>東<rt>とう</rt>京<rt>きょう</rt></ruby>へ」"
)
JAPANESE = (
    '<h1 id="h">灯台<sup><a href="#n1">1</a></sup></h1>'
    f'<p>{RUBY}<a epub:type="noteref" href="b.xhtml#n2">*</a></p>'
    '<p>式<img src="i.png" alt="E=mc2"/>だ。</p>'
    '<aside epub:type="footnote" id="n1"><p>題の注。</p></aside>'
)


def test_a_source_shows_readings_notes_and_objects_like_a_translation_does(tmp_path):
    pages = {"a.xhtml": JAPANESE, "b.xhtml": '<p id="n2"><a href="a.xhtml#h">*</a> 地名。</p>'}
    path = write_book(tmp_path / "ja.epub", pages, {"a.xhtml": "灯台"})
    book = wy.Epub.open(path)
    heading, line, formula, *_ = [u for u in book.editor().units if u.role in ("title", "body")]
    read = {unit.text.text: unit.text for unit in wy.read(path)}
    assert line.text.text == "「小鳥遊〘たかなし〙先輩、東京〘とうきょう〙へ」\ufffc"
    for unit in (heading, line, formula):
        other = read[unit.text.text]
        assert unit.text.readings == other.readings
        assert [(p.data, p.note) for p in unit.text.placeholders] == [
            (p.data, p.note) for p in other.placeholders
        ]
    assert [heading.text.placeholders[0].hint, line.text.placeholders[0].hint] == [
        "題の注。",
        "地名。",
    ]
    assert formula.text.placeholders[0].hint == '<img src="i.png" alt="E=mc2"/>'
    [shared] = [u for u in book.handoff()["units"] if u["id"] == heading.id]
    assert shared["objects"] == [
        {"kind": "noteref", "href": "#n1", "hint": "題の注。", "note": True}
    ]
    # Pronunciation and note marks do not get in the way of a change next to them.
    changes = book.editor().edit()
    changes.replace(next(book.editor().search("先輩")), "さん")
    page = member(
        book.edit(changes, allow_body=True).commit().export(tmp_path / "o.epub"), "a.xhtml"
    )
    assert page.count(RUBY.replace("先輩", "さん")) == 1
    changes = book.editor().edit()
    changes.replace(next(book.editor().search("東京へ")), "京都へ")
    with pytest.raises(ValueError, match="across markup.*東京〘とうきょう〙へ"):
        book.edit(changes, allow_body=True)


def test_prose_and_notes_change_only_on_purpose(tmp_path):
    path = write_book(tmp_path / "ja.epub", {"a.xhtml": JAPANESE}, {"a.xhtml": "灯台"})
    book = wy.Epub.open(path)
    changes = book.editor().edit()
    for hit in book.editor().search("灯台"):
        changes.replace(hit, "燈台")
    plan = book.edit(changes)  # The heading and its label.
    [link] = [row for row in book.links if row.type == "noteref"]
    plan.set_field("a.xhtml", link.node, "href", expected=link.raw_href, value="a.xhtml#n1")
    assert len(plan.preview()["changes"]) == 3
    nodes = {row["text"]: row["node"] for row in book.nodes("a.xhtml")}
    for text in ("たかなし", "題の注。", "小鳥遊"):
        with pytest.raises(ValueError, match=f"allow_body.*a.xhtml, node .*{text}"):
            plan.set_field("a.xhtml", nodes[text], "text", expected=text, value="x")
    allowed = book.edit(allow_body=True)
    allowed.set_field("a.xhtml", nodes["たかなし"], "text", expected="たかなし", value="ことり")
    data = json.loads(allowed.to_json())
    assert book.load_plan(json.dumps(data)).preview()["changes"][0]["after"] == "ことり"
    with pytest.raises(ValueError, match="allow_body"):
        book.load_plan(json.dumps(data | {"allow_body": False}))


def test_a_page_cannot_leave_the_book_through_its_manifest_entry(tmp_path):
    path = write_book(tmp_path / "book.epub")
    book = wy.Epub.open(path)
    entries = {row["href"]: row["node"] for row in book.nodes("c.opf") if row["tag"] == "item"}
    for allow_body in (False, True):
        plan = book.edit(allow_body=allow_body)
        plan.set_field("c.opf", entries["2.xhtml"], "href", expected="2.xhtml", value="1.xhtml")
        with pytest.raises(ValueError, match="2.xhtml.*would leave the book"):
            plan.preview()
    # An entry whose file is missing can be repaired, but not with a page declared elsewhere.
    broken = tmp_path / "broken.epub"
    with ZipFile(path) as old, ZipFile(broken, "w") as new:
        for name in old.namelist():
            new.writestr("Two.xhtml" if name == "2.xhtml" else name, old.read(name))
    book = wy.Epub.open(broken)
    assert {"resource": "2.xhtml", "issue": "missing_resource"} in book.issues
    twice = book.edit()
    twice.set_field("c.opf", entries["2.xhtml"], "href", expected="2.xhtml", value="1.xhtml")
    with pytest.raises(ValueError, match="1.xhtml.*already"):
        twice.preview()
    plan = book.edit()
    plan.set_field("c.opf", entries["2.xhtml"], "href", expected="2.xhtml", value="Two.xhtml")
    links = [row for row in book.links if row.resource_href == "2.xhtml" and row.tag == "a"]
    for link in links:
        value = link.raw_href.replace("2.xhtml", "Two.xhtml")
        plan.set_field(link.resource, link.node, "href", expected=link.raw_href, value=value)
    repaired = plan.commit("Repair the path")
    assert [page.href for page in repaired.spine] == ["1.xhtml", "Two.xhtml"]
    assert not repaired.issues


def test_resources_can_be_listed_and_a_wrong_path_names_the_right_one(tmp_path):
    book = wy.Epub.open(write_book(tmp_path / "book.epub"))
    assert book.resources == ("c.opf", "nav.xhtml", "1.xhtml", "2.xhtml")
    wrong = "OEBPS/c.opf.*Did you mean 'c.opf'.*all 4"
    with pytest.raises(ValueError, match=wrong):
        book.nodes("OEBPS/c.opf")
    with pytest.raises(ValueError, match=wrong):
        book.edit().set_field("OEBPS/c.opf", 1, "text", expected="a", value="b")
    with pytest.raises(ValueError, match="'i.png'.*all 4"):
        book.nodes("i.png")


def test_a_preview_names_contents_entries_like_the_book_does(tmp_path):
    book = wy.Epub.open(write_book(tmp_path / "book.epub"))
    plan = book.edit()
    plan.toc.update(book.toc[1], title="Return")
    preview = plan.preview()
    revised = plan.commit()

    def rows(entries):
        return [{**vars(entry), "page": entry.page and entry.page.href} for entry in entries]

    assert preview["navigation_before"] == rows(book.navigation)
    assert preview["navigation"] == rows(revised.navigation)
    assert revised.handoff()["structure"]["navigation"] == preview["navigation"]
    assert preview["navigation"][1]["destination"] == "2.xhtml"


def test_two_independent_revision_ones_do_not_share_plans(tmp_path):
    path = write_book(tmp_path / "source.epub")
    branches = []
    for title in ("First", "Other"):
        book = wy.Epub.open(path)
        batch = book.edit()
        batch.toc.update(book.toc[0], title=title)
        branches.append(batch.commit())
    plan = branches[0].edit()
    plan.toc.remove(branches[0].toc[0])
    with pytest.raises(ValueError, match="revision"):
        branches[1].load_plan(plan.to_json())


def test_structural_edits_and_independent_inventory(tmp_path, monkeypatch):
    from wenyi_core.editing import source

    path = write_book(tmp_path / "book.epub", {"a.xhtml": '<h1 id="first">A</h1><p>B</p>'}, {})
    book = wy.Epub.open(path)
    page = book.spine[0]
    assert "first" in page.anchors
    plan = book.edit()
    plan.toc.replace([wy.TocEntry("First", page.headings[0])])
    first = plan.commit()
    assert first.toc[0].destination == "a.xhtml#first"
    edit = first.edit()
    edit.toc.insert("Other", first.spine[0], index=0)
    edit.toc.update(first.toc[0], title="A")
    second = edit.commit()
    assert [e.title for e in second.toc] == ["Other", "A"]
    edit = second.edit()
    edit.toc.move(second.toc[1], parent=None, index=0)
    edit.toc.remove(second.toc[0])
    assert edit.commit().toc[0].title == "A"
    render = source.render_epub

    def faulty_render(path, overrides, output):
        render(path, overrides, output)
        with ZipFile(output, "a") as archive:
            archive.writestr("unplanned.txt", "unexpected")
        return output

    monkeypatch.setattr(source, "render_epub", faulty_render)
    assert first.verify()["unexpected_members"] == ["unplanned.txt"]


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("config.yaml").write_text("language: {source: de, target: zh}\nllm: {preset: fake}\n")
    path = Path("book.txt")
    path.write_text("Example")
    store = WorkspaceStorage(translation_run_dir("state", "book", "zh"))
    store.init_from_document(
        Document(
            source_path=str(path),
            title="book",
            fmt="txt",
            source_lang="de",
            target_lang="zh",
            chapters=[
                Chapter(
                    index=7,
                    title="Story",
                    segments=[
                        Segment(index=3, source="Dä", target="魔"),
                        Segment(index=6, source="mon und Teufel", target="鬼与魔鬼", cont=True),
                        Segment(index=10, source="Dämonen", target="恶魔"),
                        Segment(index=13, source="Teufel", target=None),
                    ],
                )
            ],
        )
    )
    try:
        yield path, store
    finally:
        store.close()


def test_workspace_compiles_units_to_saved_slices_and_terms(saved):
    path, store = saved
    book = wy.BookWorkspace.create(path, name="Proof")
    editor = book.editor()
    (unit,) = editor.concordance(source="Dämon", target_not="恶魔")
    assert unit.text.text == "Dämon und Teufel"
    assert unit.target and unit.target.text == "魔鬼与魔鬼"
    source = editor.edit()
    source.replace(next(editor.search("Dämon")), "Geist")
    with pytest.raises(ValueError, match="read-only"):
        book.edit(source)
    change = editor.edit()
    change.replace(next(editor.search("魔鬼", side="target")), "恶魔")
    plan = book.edit(change)
    plan.glossary.add("Dämon", "恶魔")
    plan.decide("Names", "Use 恶魔", reason="Context", evidence=[unit.id])
    assert len(plan.preview()["changes"]) == 4
    result = book.load_plan(plan.to_json()).commit()
    term = result.glossary.get("Dämon")
    assert term and term.target == "恶魔"
    assert next(result.editor().search("恶魔", side="target")).after == "与魔鬼"
    assert result.decisions and not book.decisions
    assert store.load_chapter(7).segments[0].target == "魔"
    assert not store.all_terms()
    assert wy.BookWorkspace.open(path, book.id).revision == 1
    (listed,) = wy.BookWorkspace.list_workspaces(path)
    assert (listed["id"], listed["revision"], listed["discarded"]) == (book.id, 1, False)
    assert listed["name"] == "Proof"
    with pytest.raises(ValueError, match="head changed"):
        plan.commit()
    with pytest.raises(ValueError, match="another"):
        result.edit(change)
    fork = result.fork("Other")
    assert not fork.diff()
    edit = fork.edit()
    edit.glossary.update("Dämon", aliases=["Dämons"])
    changed = edit.commit().glossary.get("Dämon")
    assert changed and changed.aliases == ["Dämons"]
    assert not result.restore(0).diff()
    assert "Dämon" in result.glossary


def test_review_decisions_stay_separate_from_evidence(saved):
    path, store = saved
    rid = "review-example"
    issues = [{"chapter": 7, "index": 2, "type": "term", "issue_key": k} for k in ("a", "b", "c")]
    prefix = f"reviews/{rid}/"
    store.write_artifact(prefix + "result.json", {"review_id": rid, "issues": issues})
    store.write_artifact(
        prefix + "autofix/index.json",
        {
            "records": [
                {"issue_keys": ["a", "b"], "status": "failed", "reason": "protocol"},
                {"issue_keys": ["c"], "status": "dismissed"},
            ]
        },
    )
    book = wy.BookWorkspace.create(path, name="Review")
    store.write_artifact(prefix + "autofix/index.json", {})
    review = book.review
    assert review and review.summary["unresolved_locations"] == 1
    issue, other = review.unresolved
    assert issue.reasons == ["protocol"] and issue.unit is not None
    changes = book.editor().edit()
    changes.update(issue.unit, target="群魔")
    plan = book.edit(changes)
    plan.resolve(issue, decision="accepted", reason="Plural")
    revised = plan.commit()
    assert revised.review and revised.review.unresolved[0].issue_id == other.issue_id
    assert revised.review.unresolved[0].changed_since_snapshot
    assert revised.review.unresolved[0].snapshot_target == "恶魔"
    assert len(review.unresolved) == 2
    assert json.loads(json.dumps(revised.handoff()))["decisions"]


def test_saved_epub_uses_explicit_title_bindings_in_both_editions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("config.yaml").write_text("language: {source: en, target: zh}\nllm: {preset: fake}\n")
    path = write_book(
        Path("original.epub"),
        {
            "index.xhtml": '<p><a href="chapter.xhtml#c">Chapter 1</a></p>',
            "chapter.xhtml": '<h1 id="c">Arrival</h1><p>First paragraph.</p>',
        },
        {"chapter.xhtml#c": "One"},
    )
    document = read_epub(str(path), "en", "zh")
    store = WorkspaceStorage(translation_run_dir("state", document.title, "zh"))
    store.init_from_document(document)
    store.close()
    book = wy.BookWorkspace.create(path, name="Labels")
    group = next(g for g in book.title_groups if g["destination"] == "chapter.xhtml#c")
    assert {s["source"]: s["relations"] for s in group["linked_segments"]} == {
        "Chapter 1": ["internal_link"],
        "Arrival": ["destination"],
    }
    assert len(group["chapters"]) == 1
    editor = book.editor()
    changes = editor.edit()
    units = {unit.id: unit for unit in editor.units}
    for row in group["navigation"] + group["chapters"] + group["linked_segments"]:
        changes.update(units[row["id"]], target="第一章 抵达")
    revised = book.edit(changes).commit("Explicit labels")
    outputs = revised.export("preview.epub", bilingual=True)
    assert len(outputs) == 2
    for output in outputs:
        for name in ("index.xhtml", "chapter.xhtml", "nav.xhtml"):
            assert "第一章 抵达" in member(output, name)
        assert "chapter.xhtml#c" in member(output, "index.xhtml")
        assert "First paragraph." in member(output, "chapter.xhtml")
    assert revised.at(0).title_groups == book.title_groups


OBJECT = wy.OBJECT_CHAR


@pytest.fixture
def finished(tmp_path, monkeypatch):
    """A translated book whose notes, links and formulas already have their positions."""
    from wenyi_core.config import Config
    from wenyi_core.pipeline.orchestrator import Orchestrator

    monkeypatch.chdir(tmp_path)
    Path("config.yaml").write_text(
        "language: {source: en, target: zh}\nllm: {preset: fake}\n"
        "pipeline: {review: false, polish: false}\n"
    )
    path = write_book(Path("book.epub"))
    Orchestrator(Config.load("config.yaml"), client=BookModel()).run(str(path))
    return wy.BookWorkspace.create(path, name="Edit")


def retarget(book, find, target):
    editor = book.editor()
    changes = editor.edit()
    changes.update(next(editor.search(find)).unit, target=target)
    return book.edit(changes)


def test_correcting_a_word_keeps_notes_links_and_formulas_in_place(finished):
    editor = finished.editor()
    changes = editor.edit()
    for word in ("saw", "positive", "whole"):
        changes.replace(next(editor.search(word, side="target")), word.upper())
    plan = finished.edit(changes)
    preview = plan.preview()
    assert len(preview["changes"]) == 3 and not preview["warnings"]
    revised = finished.load_plan(plan.to_json()).commit()
    page = member(revised.export("out.epub")[0], "1.xhtml")
    assert '译She SAW <a epub:type="noteref" href="2.xhtml#n1">1</a>it.' in page
    assert "译Let <math" in page and '</math>be <a href="2.xhtml">the second page</a> POSI' in page
    assert '<a href="2.xhtml">译WHOLE link</a>' in page
    # The committed revision can be edited again without losing them.
    again = retarget(revised, "Let", f"设{OBJECT}为正数。")
    warnings = again.preview()["warnings"]
    assert [(w["id"], w["reason"]) for w in warnings] == [("segment:0:2", "position_not_preserved")]
    page = member(again.commit().export("again.epub")[0], "1.xhtml")
    assert "设<math" in page and "</math>为正数。" in page


def test_rewriting_must_place_objects_but_may_leave_a_note_open(finished):
    with pytest.raises(ValueError, match=r"U\+FFFC.*segment:0:2"):
        retarget(finished, "Let", "设其为正数。")
    placed = retarget(finished, "She saw", f"她看见{OBJECT}了。")
    assert not placed.preview()["warnings"]
    page = member(placed.commit("Placed").export("placed.epub")[0], "1.xhtml")
    assert '她看见<a epub:type="noteref" href="2.xhtml#n1">1</a>了。' in page
    left_open = retarget(finished.fork("Open"), "She saw", "她看见了。")
    assert left_open.preview()["warnings"] == [
        {"id": "segment:0:1", "reason": "position_not_preserved", "items": ["1"]}
    ]
    page = member(left_open.commit().export("open.epub")[0], "1.xhtml")
    assert '她看见了。<a epub:type="noteref"' in page


def test_first_translation_places_objects_by_character(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("config.yaml").write_text("language: {source: en, target: zh}\nllm: {preset: fake}\n")
    path = write_book(
        Path("book.epub"),
        {"1.xhtml": '<p>Alice saw <img src="i.png" alt="x"/> and left.</p>'},
        {"1.xhtml": "One"},
    )
    document = read_epub(str(path), "en", "zh")
    store = WorkspaceStorage(translation_run_dir("state", document.title, "zh"))
    store.init_from_document(document)
    store.close()
    book = wy.BookWorkspace.create(path, name="First")
    assert next(book.editor().search("Alice")).unit.text.text == f"Alice saw {OBJECT}and left."
    with pytest.raises(ValueError, match="Keep every image.*segment:0:0"):
        retarget(book, "Alice", "爱丽丝看见后离开了。").preview()
    with pytest.raises(ValueError, match="Expected 0 or 1 placeholder"):
        retarget(book, "Alice", f"爱丽丝{OBJECT}看见{OBJECT}。")
    first = retarget(book, "Alice", f"爱丽丝看见{OBJECT}后离开了。").commit()
    saved = next(first.editor().search("Alice")).unit.target
    assert saved and saved.text == f"爱丽丝看见{OBJECT}后离开了。" and not saved.unresolved
    page = member(first.export("first.epub")[0], "1.xhtml")
    assert re.search("看见<img[^>]*/>后离开了", page)
    # The object alone can move, although the words stay the same.
    moved = retarget(first, "Alice", f"{OBJECT}爱丽丝看见后离开了。").commit()
    assert re.search("<p><img[^>]*/>爱丽丝看见后", member(moved.export("m.epub")[0], "1.xhtml"))


def test_each_session_continues_from_the_revision_it_holds(saved):
    from wenyi_core.editing.workspace import Workspaces

    path, store = saved
    book = wy.BookWorkspace.create(path, name="Proof")
    for text in ("妖魔", "鬼怪"):
        changes = book.editor().edit()
        changes.update(book.editor().units[1], target=text)
        plan = book.edit(changes)
        plan.decide("Names", text, reason="Context")
        rows = plan.preview()["changes"]
        rows[-1]["after"]["decision"] = "changed by the caller"
        book = plan.commit()
    fresh = Workspaces(store, book._project.digest).read(book.id)
    assert book._book == fresh and len(book._project.views) == 1
    assert book.decisions["decision:Names"]["decision"] == "鬼怪"
    # Another writer can still get ahead of the revision held here.
    other = wy.BookWorkspace.open(path, book.id)
    late = book.edit()
    late.glossary.add("Teufel", "魔鬼")
    ahead = other.edit()
    ahead.glossary.add("Teufel", "恶魔")
    ahead.commit()
    with pytest.raises(ValueError, match="head changed"):
        late.commit()


def item(key, start, end, **fields):
    mode = "point" if start == end else "range"
    return {"id": key, "mode": mode, "source_start": start, "source_end": end, **fields}


def saved_book(*segments):
    from wenyi_core.editing.snapshot import Book

    return Book(
        terms={}, manifest={"chapters": []}, chapters={0: Chapter(index=0, segments=list(segments))}
    )


def edited(book, find, value):
    """Replace ``find`` in the translation, or assign the first paragraph a new one."""
    from wenyi_core.editing.operations import apply_edits
    from wenyi_core.editing.query import position_warnings
    from wenyi_core.editing.units import SavedUnits

    content = SavedUnits.from_book(book)
    changes = content.editor.edit()
    if find is None:
        changes.update(0, target=value)
    else:
        changes.replace(next(content.editor.search(find, side="target")), value)
    after = book.branch()
    apply_edits(after, content.compile(changes))
    return after, position_warnings(book, after)


def long_paragraph(*targets):
    """One paragraph a workflow saved as three slices, followed by another paragraph."""
    sources = ["He came. He sat.", " He ate. He drank.", " He slept. He left."]
    rows = [
        Segment(index=i, source=source, target=target, cont=i > 0)
        for i, (source, target) in enumerate(zip(sources, targets, strict=True))
    ]
    return saved_book(*rows, Segment(index=3, source="Next.", target="下一段。"))


def targets(book):
    return [segment.target for segment in book.chapters[0].segments]


@pytest.mark.parametrize(
    "before", [(None, None, None), ("他来了。他坐下。", None, None), ("", "", "")]
)
def test_a_first_translation_is_divided_like_its_source(before):
    text = "他来了。他坐下了。他吃了。他喝了点东西。他睡了。他离开了。"
    after, _ = edited(long_paragraph(*before), None, text)
    assert targets(after) == [
        "他来了。他坐下了。",
        "他吃了。他喝了点东西。",
        "他睡了。他离开了。",
        "下一段。",
    ]


def test_rewriting_a_long_paragraph_leaves_equal_slices_alone():
    book = long_paragraph("他来了。他坐下。", "他吃了。他喝了。", "他睡了。他离开。")
    after, _ = edited(book, None, "他来了。他坐下。他慢慢地吃了一顿。他又喝了。他睡了。他离开。")
    assert targets(after)[:3] == [
        "他来了。他坐下。",
        "他慢慢地吃了一顿。他又喝了。",
        "他睡了。他离开。",
    ]
    # A replacement may cross from one slice into the next, which the editor cannot show.
    after, _ = edited(after, "又喝了。他睡", "喝了很多酒。最后他睡着")
    assert targets(after)[1:3] == ["他慢慢地吃了一顿。他喝了很多酒。", "最后他睡着了。他离开。"]
    # An export would show the source of a blank slice next to the new translation.
    after, _ = edited(after, None, "他来过。")
    assert "".join(text or "" for text in targets(after)[:3]) == "他来过。" and all(targets(after))
    with pytest.raises(ValueError, match="saved in 3 parts.*at least 3 characters.*segment:0:0"):
        edited(after, None, "嗯")
    after, _ = edited(after, None, "")
    assert targets(after) == ["", "", "", "下一段。"]


def test_slices_without_text_and_paragraphs_left_out_stay_as_they_are():
    rows = [("One.", False), ("\n", True), ("Two.", True)]
    segments = [Segment(index=i, source=text, cont=cont) for i, (text, cont) in enumerate(rows)]
    after, _ = edited(saved_book(*segments), None, "一。二。")
    assert targets(after) == ["一。", None, "二。"]
    after, _ = edited(after, "二", "两")  # The unit counts as translated.
    assert targets(after) == ["一。", None, "两。"]
    skipped = [s.model_copy(update={"meta": {"skip_translation": True}}) for s in segments]
    with pytest.raises(ValueError, match="left out of the translation.*segment:0:0"):
        edited(saved_book(*skipped), None, "一。二。")


def test_dividing_a_text_loses_nothing_and_never_splits_a_character():
    from random import Random

    from wenyi_core.editing.mapping import divide

    def rewrite(parts, value):
        return divide(parts, [(0, sum(map(len, parts)), value)])

    parts = ["甲" * 900 + "。", "乙" * 900 + "。", "丙" * 60 + "。"]
    # Without sentences, a long text is divided between words, or between characters.
    words = rewrite(parts, "word " * 600)
    assert [len(part) for part in words] == pytest.approx([1450, 1450, 100], abs=10)
    assert all(part.startswith((" word", "word")) for part in words)
    flags = rewrite(parts, "🇨🇳" * 1500)
    assert all(part and len(part) % 2 == 0 for part in flags)
    # A quotation mark or a note after a full stop belongs to its sentence.
    quoted = rewrite(["“A.”", " B."], f"“甲。”{OBJECT}乙。")
    assert quoted == [f"“甲。”{OBJECT}", "乙。"]
    # Text that only follows an edit keeps its boundary, wherever that is.
    assert divide(["One. Tw", "o. Three."], [(0, 3, "Once more")]) == ["Once more. Tw", "o. Three."]
    assert divide(["甲。", "乙。"], [(0, 4, "甲。丙。乙。")]) == ["甲。", "丙。乙。"]
    random = Random(5)
    for _ in range(500):
        old = ["".join(random.choices("ab。. \n", k=random.randrange(1, 9))) for _ in range(4)]
        text = "".join(old)
        marks = sorted(random.sample(range(len(text) + 1), 4))
        edits = [
            (start, end, "".join(random.choices("cd。. \n", k=random.randrange(12))))
            for start, end in (marks[:2], marks[2:])
        ]
        (a, b, first), (c, d, second) = edits
        expected = text[:a] + first + text[b:c] + second + text[d:]
        needed = sum(bool(part.strip()) for part in old)
        if 0 < len("".join(expected.split())) < needed:
            continue
        result = divide(old, edits)
        assert len(result) == 4 and "".join(result) == expected
        if expected.strip():
            assert all(new.strip() for part, new in zip(old, result) if part.strip())
        assert divide(old, []) == old == rewrite(old, text)


def test_a_plan_states_the_text_of_every_slice(saved):
    path, store = saved
    book = wy.BookWorkspace.create(path, name="Whole")
    text = "恶魔。还有撒旦，也就是魔鬼。"
    plan = retarget(book, "Dämon und", text)
    slices = {op["id"]: op["target"] for op in json.loads(plan.to_json())["operations"]}
    assert slices == {"segment:7:3": "恶魔。", "segment:7:6": "还有撒旦，也就是魔鬼。"}
    revised = book.load_plan(plan.to_json()).commit()
    assert next(revised.editor().search("Dämon und")).unit.output.text == text
    [out] = revised.export("whole.txt")
    assert text in out.read_text(encoding="utf-8")
    assert store.load_chapter(7).segments[1].target == "鬼与魔鬼"
    # Publishing one slice without the other would repeat or lose sentences.
    preview = revised.publish(only=["segment:7:3"])
    assert [row["id"] for row in preview["changes"]] == list(slices)


def test_a_new_revision_keeps_the_units_no_edit_touched(saved):
    path, _ = saved
    book = wy.BookWorkspace.create(path, name="Same")
    before = book.editor()
    revised = retarget(book, "Dämonen", "群魔").commit()
    after = revised.editor()
    kept = [old is new for old, new in zip(before.units, after.units, strict=True)]
    assert kept == [True, False, True, False]  # The title is described anew every time.
    fresh = wy.BookWorkspace.open(path, book.id).editor()
    assert after.units == fresh.units and after is not before
    # Other revisions and copies are read from the stored history, whatever was kept.
    assert revised.at(0).editor().units == before.units
    assert revised.restore(0).editor().units == before.units
    assert revised.fork("Other").editor().units == after.units


def test_the_next_edit_does_not_read_a_whole_translation_again(saved, monkeypatch):
    from wenyi_core.editing.workspace import Workspaces

    path, _ = saved
    book = retarget(wy.BookWorkspace.create(path, name="Next"), "Dämonen", "魔王").commit()
    book = retarget(book, "Dämonen", "撒旦").commit()
    numbers = []
    read = Workspaces._read_revision
    monkeypatch.setattr(
        Workspaces,
        "_read_revision",
        lambda self, copy, number: numbers.append(number) or read(self, copy, number),
    )
    plan = retarget(book, "Dämonen", "群魔")
    assert len(plan.preview()["changes"]) == 1 and plan.commit().revision == 3
    assert set(numbers) == {2}


def test_an_edit_copies_only_the_paragraph_it_changes():
    book = saved_book(
        Segment(index=0, source="One", target="一", meta={"annotations": {"items": []}}),
        Segment(index=1, source="Two ", target="二"),
        Segment(index=2, source="halves", target="半", cont=True),
        Segment(index=3, source="Three", target="三"),
    )
    original = [segment.model_copy(deep=True) for segment in book.chapters[0].segments]
    after, _ = edited(book, "半", "份")
    shared = [old is new for old, new in zip(book.chapters[0].segments, after.chapters[0].segments)]
    assert shared == [True, False, False, True]
    assert book.chapters[0].segments == original


@pytest.mark.parametrize("pdf", [False, True])
def test_objects_between_continuations_keep_their_slice_and_storage(pdf):
    marker = "〘object:f〙"
    formula = item("f", 4, 4, relation="inline_object", marker=marker, protected=pdf)
    key = "pdf_annotations" if pdf else "annotations"
    book = saved_book(
        Segment(
            index=0,
            source="Let ",
            target=f"设{marker}",
            meta={key: {"source_length": 16, "items": [formula]}},
        ),
        Segment(index=1, source="be positive.", target="为正数。", cont=True),
    )
    after, warnings = edited(book, "正数", "正整数")
    first, second = after.chapters[0].segments
    # Only the PDF bridge reads objects from the stored text.
    assert first.target == (f"设{marker}" if pdf else "设")
    assert second.target == "为正整数。" and not warnings
    [row] = first.meta[key]["placements"]
    assert (row["target_start"], row["target_end"], row["status"]) == (1, 1, "aligned")
    assert book.chapters[0].segments[0].target == f"设{marker}"
    # The rebuilt view finds the formula where the first slice ends.
    after, _ = edited(after, "设", "令")
    assert after.chapters[0].segments[0].target == (f"令{marker}" if pdf else "令")
    # A new translation of the whole paragraph takes the formula along.
    after, warnings = edited(after, None, f"{OBJECT}大于零。这里就是这样假设的。")
    first, second = after.chapters[0].segments
    assert first.target == (f"{marker}大于零。" if pdf else "大于零。")
    assert second.target == "这里就是这样假设的。" and not warnings
    [row] = first.meta[key]["placements"]
    assert (row["target_start"], row["status"]) == (0, "aligned")


def test_word_styles_follow_an_edit_and_unsafe_ranges_are_refused():
    from wenyi_core.text.alignment import target_digest

    row = {"id": "s", "mode": "range", "target_start": 2, "target_end": 4, "status": "aligned"}
    styles = {
        "items": [item("s", 4, 8, bold=True)],
        "placements": [row],
        "target_digest": target_digest("他是真的好人"),
    }
    book = saved_book(
        Segment(
            index=0, source="He's real good.", target="他是真的好人", meta={"docx_styles": styles}
        )
    )
    after, warnings = edited(book, "他", "那个人")
    [moved] = after.chapters[0].segments[0].meta["docx_styles"]["placements"]
    assert (moved["target_start"], moved["target_end"], moved["bold"]) == (4, 6, True)
    assert not warnings
    with pytest.raises(ValueError, match="span boundary: '的好'.*segment:0:0"):
        edited(book, "的好", "的大好")


def test_previews_share_change_rows_and_reject_empty_plans(tmp_path, finished):
    path = write_book(tmp_path / "source.epub")
    book = wy.Epub.open(path)
    changes = book.editor().edit()
    changes.replace(next(book.editor().search("Second")), "Third")
    plan = book.edit(changes, allow_body=True)
    [change] = plan.preview()["changes"]
    assert (change["before"], change["after"]) == ("Second.", "Third.")
    revised = plan.commit()
    assert revised.diff(book)["changes"] == [change]
    toc = revised.edit()
    toc.toc.insert("Notes", revised.spine[1])
    [change] = toc.preview()["changes"]
    assert change["id"] == "nav.xhtml"
    assert [e["title"] for e in change["after"]][-1] == "Notes"
    assert len(change["after"]) == len(change["before"]) + 1
    saved = retarget(finished, "Second", "第二。").preview()["changes"]
    assert all({"id", "before", "after"} <= row.keys() for row in [change, *saved])
    for empty in (book.edit(), revised.edit(), finished.edit()):
        for use in (empty.preview, empty.commit, empty.to_json):
            with pytest.raises(ValueError, match="^This plan has no changes"):
                use()


def test_every_unsafe_location_is_named_at_once(tmp_path):
    body = "<p>A <b>na</b>me.</p><p>name</p><p>Our <i>n</i>ame.</p>"
    book = wy.Epub.open(write_book(tmp_path / "b.epub", {"c.xhtml": body}, {}))
    changes = book.editor().edit()
    for hit in book.editor().search("name"):
        changes.replace(hit, "title")
    with pytest.raises(ValueError) as error:
        book.edit(changes, allow_body=True)
    first, second = str(error.value).splitlines()
    assert "'name'" in first and "A name." in first and "c.xhtml:" in first
    assert "Our name." in second

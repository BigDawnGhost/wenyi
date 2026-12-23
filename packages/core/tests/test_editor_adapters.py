"""Public API checks for exact source edits and pinned translation workspaces."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest
import wenyi_core as wy
from wenyi_core.formats.ingest.epub_reader import read_epub
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.storage.run_store import translation_run_dir
from wenyi_core.storage.workspace import WorkspaceStorage

from tests.engine_books import member, write_book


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
    plan = book.edit(edits)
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
        book.edit(unsafe)
    unsafe = book.editor().edit()
    unsafe.replace(next(book.editor().search("First\nLast")), "First Last")
    with pytest.raises(ValueError, match="line break"):
        book.edit(unsafe)
    changes = book.editor().edit()
    changes.replace(heading, "First")
    result = book.edit(changes).commit()
    assert [hit.unit.role for hit in result.editor().search("One")] == ["body", "navigation"]
    assert not (tmp_path / "state").exists()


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
    assert wy.BookWorkspace.list_workspaces(path)[0]["head"] == 1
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

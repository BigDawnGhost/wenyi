"""A workspace is not a second mutable copy of the official project."""

import pytest
from wenyi_core.editing import EditPlan, Workspaces
from wenyi_core.editing.query import differences, title_groups
from wenyi_core.editing.snapshot import Book
from wenyi_core.errors import ArtifactCorrupt
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.storage.file import FileStorage


@pytest.fixture
def project(tmp_path):
    source = tmp_path / "book.txt"
    source.write_text("Ada", encoding="utf-8")
    store = FileStorage(str(tmp_path / "run"))
    manifest = store.init_from_document(
        Document(source_path=str(source), fmt="txt", source_lang="en", target_lang="zh")
    )
    with store.lock():
        store.upsert_term(GlossaryTerm("Ada", "艾达", note="original", aliases=["A"]))
        store.upsert_term(GlossaryTerm("Ben", "本"))
    try:
        yield Workspaces(store, manifest["source_sha256"])
    finally:
        store.close()


def plan(workspace, *edits, head=0):
    return EditPlan.model_validate(
        {
            "version": 1,
            "workspace": workspace,
            "base_revision": head,
            "summary": "Edit terms",
            "operations": list(edits),
        }
    )


RENAME = {"op": "glossary.update", "source": "Ada", "target": "阿达"}
DELETE = {"op": "glossary.delete", "source": "Ben"}
ADD = {"op": "glossary.add", "source": "Carla", "target": "卡拉", "type": "person"}


def test_shared_page_keeps_distinct_destinations_and_unbound_chapters():
    entries = [
        {"entry_id": "a", "target_key": "book.xhtml#a", "segment_anchor": "first"},
        {"entry_id": "b", "target_key": "book.xhtml#b", "segment_anchor": "second"},
        {"entry_id": "parent", "raw_href": ""},
    ]
    for entry in entries:
        entry["title"] = "Introduction"
    rows = [
        {"index": 0, "href": "book.xhtml", "toc_entry_id": "a"},
        {"index": 1, "href": "book.xhtml", "toc_entry_id": "b"},
        {"index": 2, "href": "book.xhtml"},
    ]
    links = [
        {"relation": "internal_link", "target_key": "book.xhtml#" + fragment}
        for fragment in ("a", "b", "b")
    ]
    segments = [
        Segment(index=1, source="Not a heading"),
        Segment(index=2, source="Unlinked heading", kind="heading"),
        Segment(index=3, source="Still prose"),
        Segment(index=4, source="See both", anchor="first", meta={"annotations": {"items": links}}),
    ]
    view = Book(
        terms={},
        manifest={"chapters": rows, "meta": {"toc_entries": entries}},
        chapters={0: Chapter(index=0, segments=segments), 1: Chapter(index=1), 2: Chapter(index=2)},
    )
    a, b, parent, independent = title_groups(view)
    assert [a["destination"], b["destination"]] == ["book.xhtml#a", "book.xhtml#b"]
    assert [item["id"] for item in a["linked_segments"]] == ["segment:0:4"]
    assert a["linked_segments"][0]["relations"] == ["destination", "internal_link"]
    assert [item["relations"] for item in b["linked_segments"]] == [["internal_link"]]
    assert parent["destination"] is None and parent["chapters"] == []
    assert independent["destination"] is None and independent["navigation"] == []
    assert independent["chapters"][0]["id"] == "chapter:2"


def test_shared_snapshot_and_copy_on_write(project):
    store = project.store
    first = project.create("One")["workspace"]
    second = project.create("Two")["workspace"]
    assert len(store.list_artifacts("workspace-bases/v1/")) == 1
    original = {key: store.read_artifact(key) for key in store.list_artifacts("workspaces/")}
    with store.lock():
        store.resolve_term("Ada", "官方")
    edits = plan(first, RENAME, DELETE, ADD)
    preview = project.apply(edits, dry_run=True)
    assert preview["head"] == 0
    assert not differences(project.read(first, 0), project.read(first))
    receipt = project.apply(edits, dry_run=False)
    assert receipt["head"] == 1
    assert (
        receipt["changes"]
        == preview["changes"]
        == differences(project.read(first, 0), project.read(first))
    )
    assert [c["source"] for c in receipt["changes"]] == ["Ada", "Ben", "Carla"]
    assert receipt["changes"][1]["after"] is None
    assert receipt["changes"][2]["before"] is None
    assert len(store.list_artifacts("workspaces/")) == len(original) + 1
    assert all(store.read_artifact(key) == value for key, value in original.items())
    record = store.read_artifact(f"workspaces/v1/{first}/1.json")
    assert record["operations"] == [RENAME, DELETE, ADD]
    assert "baseline" not in record
    ada, carla = [term for term in project.read(first).terms.values() if term]
    assert ada.target == "阿达" and ada.note == "original" and ada.aliases == ["A"]
    assert carla.type == "person"
    assert project.read(second).terms == project.read(first, 0).terms
    assert project.read(second).terms["Ada"].target == "艾达"
    assert [term.target for term in store.all_terms()] == ["官方", "本"]
    assert project.create("Later")["baseline"] != project.history(first)[0]["baseline"]


def test_restore_is_an_append_and_can_itself_be_restored(project):
    workspace = project.create("Names")["workspace"]
    project.apply(plan(workspace, RENAME), dry_run=False)
    project.apply(plan(workspace, DELETE, head=1), dry_run=False)
    before = project.history(workspace)
    preview = project.restore(workspace, 0, expected_head=2, dry_run=True)
    assert len(preview["changes"]) == 2 and preview["head"] == 2
    assert project.history(workspace) == before
    project.restore(workspace, 0, expected_head=2, dry_run=False)
    assert project.read(workspace) == project.read(workspace, 0)
    project.apply(plan(workspace, ADD, head=3), dry_run=False)
    assert [term.target for term in project.read(workspace).terms.values() if term] == [
        "艾达",
        "本",
        "卡拉",
    ]
    project.restore(workspace, 2, expected_head=4, dry_run=False)
    assert project.read(workspace).terms == project.read(workspace, 2).terms
    history = project.history(workspace)
    assert history[:3] == before
    assert history[3]["restore"] == 0 and history[5]["restore"] == 2
    with pytest.raises(ValueError, match="head changed"):
        project.restore(workspace, 1, expected_head=4, dry_run=False)
    with pytest.raises(ValueError, match="restore reference"):
        project.restore(workspace, 6, expected_head=5, dry_run=False)
    assert project.history(workspace) == history


@pytest.mark.parametrize(
    "bad",
    [
        {**RENAME, "target": "   "},
        {**RENAME, "status": "resolved"},
        {**RENAME, "target": None},
        {**DELETE, "note": "ignored"},
        {"op": "glossary.update", "source": "Ben"},
        {"op": "glossary.add", "source": "New"},
        {"op": "glossary.delete", "source": "Absent"},
        {"op": "glossary.add", "source": "Ada", "target": "冲突"},
        ADD,
    ],
)
def test_invalid_batch_cannot_publish_a_prefix(project, bad):
    workspace = project.create("Invalid")["workspace"]
    with pytest.raises(ValueError):
        project.apply(plan(workspace, ADD, bad), dry_run=False)
    assert project.read(workspace) == project.read(workspace, 0)
    assert len(project.history(workspace)) == 1


def test_interleaved_writers_check_head_at_publication(project, monkeypatch):
    workspace = project.create("Race")["workspace"]
    other = Workspaces(FileStorage(project.store.run_dir), project.identity["source_sha256"])
    append = project._append

    def concurrent_append(record):
        other.apply(plan(workspace, DELETE), dry_run=False)
        append(record)

    monkeypatch.setattr(project, "_append", concurrent_append)
    with pytest.raises(ValueError, match="head changed"):
        project.apply(plan(workspace, RENAME), dry_run=False)
    assert [term.target for term in project.read(workspace).terms.values() if term] == ["艾达"]


def test_interrupted_publication_and_retry(project, monkeypatch):
    store = project.store
    write = store.write_artifact

    def interrupted(key, value):
        if key.startswith("workspaces/"):
            raise OSError("interrupted")
        write(key, value)

    monkeypatch.setattr(store, "write_artifact", interrupted)
    with pytest.raises(OSError):
        project.create("Failed")
    assert project.list_workspaces() == []
    monkeypatch.setattr(store, "write_artifact", write)
    workspace = project.create("Retry")["workspace"]
    assert len(store.list_artifacts("workspace-bases/v1/")) == 1
    edits = plan(workspace, RENAME)
    monkeypatch.setattr(store, "write_artifact", interrupted)
    with pytest.raises(OSError):
        project.apply(edits, dry_run=False)
    assert project.history(workspace)[-1]["revision"] == 0
    monkeypatch.setattr(store, "write_artifact", write)
    project.apply(edits, dry_run=False)
    with pytest.raises(ValueError, match="head changed"):
        project.apply(edits, dry_run=False)
    assert len(project.history(workspace)) == 2


def test_missing_revision_or_corrupt_baseline_fails_closed(project):
    workspace = project.create("Corrupt")["workspace"]
    project.apply(plan(workspace, DELETE), dry_run=False)
    project.store.write_artifact(project.store.list_artifacts("workspace-bases/v1/")[0], {})
    with pytest.raises(ArtifactCorrupt, match="baseline"):
        project.read(workspace)
    project.store.delete_artifact(f"workspaces/v1/{workspace}/0.json")
    with pytest.raises(ArtifactCorrupt, match="history"):
        project.read(workspace)

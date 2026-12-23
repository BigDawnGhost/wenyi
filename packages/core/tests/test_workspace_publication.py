from pathlib import Path

import pytest
from wenyi_core.editing import EditPlan, Workspaces
from wenyi_core.editing.execution import report
from wenyi_core.editing.publication import publications, publish
from wenyi_core.errors import ArtifactCorrupt
from wenyi_core.files.atomic_write import write_text_atomic
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.storage.workspace import WorkspaceStorage


@pytest.fixture
def editing(tmp_path):
    source = tmp_path / "input.txt"
    source.write_text("Ada")
    store = WorkspaceStorage(str(tmp_path / "run"))
    manifest = store.init_from_document(
        Document(
            source_path=str(source),
            fmt="txt",
            source_lang="en",
            target_lang="zh",
            chapters=[
                Chapter(
                    index=5,
                    title="First",
                    segments=[
                        Segment(index=7, source="Ada", target="A"),
                        Segment(index=9, source="Ben", target="B"),
                    ],
                )
            ],
        )
    )
    with store.lock():
        store.upsert_term(GlossaryTerm("Ada", "A"))
        store.upsert_term(GlossaryTerm("Ben", "B"))
    project = Workspaces(store, manifest["source_sha256"])
    workspace = project.create("Edit")["workspace"]
    project.apply(
        EditPlan.model_validate(
            {
                "version": 1,
                "summary": "Edit",
                "workspace": workspace,
                "base_revision": 0,
                "operations": [
                    {"op": "segment.update", "id": "segment:5:7", "target": ""},
                    {"op": "glossary.delete", "source": "Ada"},
                    {"op": "title.update", "id": "chapter:5", "target": "Chapter One"},
                ],
            }
        ),
        dry_run=False,
    )
    try:
        yield store, project, workspace
    finally:
        store.close()


def test_review_evidence_is_frozen_and_interrupted_autofix_has_priority(editing):
    store, project, workspace = editing
    prefix = "reviews/review-20261221/"
    store.write_artifact(prefix + "result.json", {"issues": ["before"]})
    frozen = project.create("Read review")["workspace"]
    store.write_artifact(prefix + "result.json", {"issues": ["later"]})
    assert report(store, project, frozen, 0)["review"] == {"issues": ["before"]}
    store.write_artifact(prefix + "autofix/index.json", {"status": "applying"})
    with pytest.raises(ValueError, match="pending Review Autofix"):
        publish(store, project, workspace=workspace, expected_head=1)
    assert not publications(store)


def test_recover_after_partial_publication(editing, monkeypatch):
    store, project, workspace = editing
    args = {"workspace": workspace, "expected_head": 1}
    preview = publish(store, project, **args)
    with monkeypatch.context() as patch:

        def fail(_):
            raise OSError("interrupted")

        patch.setattr(store, "save_manifest", fail)
        with pytest.raises(OSError, match="interrupted"):
            publish(store, project, confirm=preview["approval"], **args)
    reopened = WorkspaceStorage(store.run_dir, create=False)
    with pytest.raises(ValueError, match="BookWorkspace.recover"):
        reopened.load_chapter(5)
    with pytest.raises(ValueError, match="different source"):
        reopened.recover("0" * 64)
    receipt = reopened.recover(project.identity["source_sha256"])
    assert not reopened.recover(project.identity["source_sha256"])["recovered"]
    assert len(publications(reopened)) == 1
    assert reopened.load_chapter(5).segments[0].target == ""
    assert reopened.load_manifest()["chapters"][0]["title_translated"] == "Chapter One"
    assert [t.source for t in reopened.all_terms()] == ["Ben"]
    undo = publish(reopened, project, undo=receipt["publication"])
    publish(reopened, project, undo=receipt["publication"], confirm=undo["approval"])
    assert reopened.load_chapter(5).segments[0].target == "A"
    assert [t.source for t in reopened.all_terms()] == ["Ada", "Ben"]
    reopened.close()


def save_target(store, segment, target):
    """Edit the official project the way somebody else would."""
    chapter = store.load_chapter(5)
    chapter.segments[segment].target = target
    store.save_chapter(chapter)


def test_a_publication_records_and_undoes_only_the_segments_it_changed(editing):
    store, project, workspace = editing
    done = confirm(store, project, workspace=workspace, expected_head=1)["publication"]
    images = store.publication(done)["images"]
    assert set(images) == {"manifest", "terms", "segment:5:7"}
    assert [images["segment:5:7"][side]["target"] for side in ("before", "after")] == ["A", ""]
    # Undoing it keeps what somebody else has written next to it since.
    save_target(store, 1, "User edit")
    preview = publish(store, project, undo=done)
    assert "segment:5:9" not in {row["id"] for row in preview["changes"]}
    confirm(store, project, undo=done)
    assert [s.target for s in store.load_chapter(5).segments] == ["A", "User edit"]
    # The published text itself is a conflict once somebody else has changed it.
    again = confirm(store, project, workspace=workspace, expected_head=1)["publication"]
    save_target(store, 0, "User edit")
    [conflict] = publish(store, project, undo=again)["conflicts"]
    assert (conflict["id"], conflict["before"]) == ("segment:5:7", "User edit")


@pytest.mark.parametrize("damage", ["changed", "missing"])
def test_recovery_writes_nothing_unless_every_segment_is_as_recorded(editing, monkeypatch, damage):
    store, project, workspace = editing
    args = edit(project, workspace, 1, retarget("Second", 9))
    preview = publish(store, project, **args)
    original = store.load_chapter(5)
    with monkeypatch.context() as patch:

        def fail(_):
            raise OSError("interrupted")

        patch.setattr(store, "save_chapter", fail)
        with pytest.raises(OSError, match="interrupted"):
            publish(store, project, confirm=preview["approval"], **args)
    # An older program does not know the pending publication and may still write.
    found = original.model_copy(deep=True)
    if damage == "changed":
        found.segments[1].target = "User edit"
    else:
        del found.segments[1]
    write_text_atomic(store.chapter_path(5), found.model_dump_json())
    digest = project.identity["source_sha256"]
    with pytest.raises(ArtifactCorrupt, match="segment:5:9|unknown segments"):
        WorkspaceStorage(store.run_dir, create=False).recover(digest)
    assert Chapter.model_validate_json(Path(store.chapter_path(5)).read_text()) == found
    write_text_atomic(store.chapter_path(5), original.model_dump_json())
    reopened = WorkspaceStorage(store.run_dir, create=False)
    assert reopened.recover(digest)["recovered"]
    assert [s.target for s in reopened.load_chapter(5).segments] == ["", "Second"]
    reopened.close()


def test_approval_binds_both_versions_and_allows_selection(editing):
    store, project, workspace = editing
    args = {"workspace": workspace, "expected_head": 1}
    preview = publish(store, project, **args)
    chapter = store.load_chapter(5)
    chapter.segments[1].target = "User edit"
    store.save_chapter(chapter)
    with pytest.raises(ValueError, match="not approved"):
        publish(store, project, confirm=preview["approval"], **args)
    chapter.segments[0].target = "Conflict"
    store.save_chapter(chapter)
    conflict = publish(store, project, **args)
    assert conflict["approval"] is None
    assert conflict["conflicts"][0]["id"] == "segment:5:7"
    only = ("chapter:5",)
    selected = publish(store, project, only=only, **args)
    publish(store, project, confirm=selected["approval"], only=only, **args)
    assert store.load_chapter(5) == chapter
    assert [t.source for t in store.all_terms()] == ["Ada", "Ben"]


def edit(project, workspace, head, *operations):
    plan = {"version": 1, "summary": "Edit", "workspace": workspace, "base_revision": head}
    project.apply(EditPlan.model_validate({**plan, "operations": list(operations)}), dry_run=False)
    return {"workspace": workspace, "expected_head": head + 1}


def confirm(store, project, **args):
    preview = publish(store, project, **args)
    assert not preview["conflicts"]
    return publish(store, project, confirm=preview["approval"], **args)


def retarget(target, segment=7):
    return {"op": "segment.update", "id": f"segment:5:{segment}", "target": target}


def test_a_workspace_can_publish_the_same_location_repeatedly(editing):
    store, project, workspace = editing
    only = ("segment:5:7",)
    confirm(store, project, workspace=workspace, expected_head=1, only=only)
    args = edit(project, workspace, 1, retarget("Second"))
    preview = publish(store, project, **args)
    assert not preview["conflicts"]
    # What the first publication left out is still waiting.
    assert {row["id"] for row in preview["changes"]} == {"segment:5:7", "term:Ada", "chapter:5"}
    assert not any(row["reason"].startswith("glossary") for row in preview["warnings"])
    confirm(store, project, **args)
    assert store.load_chapter(5).segments[0].target == "Second"
    assert not publish(store, project, only=only, **args)["changes"]
    with pytest.raises(ValueError, match="unknown locations: segment:5:99"):
        publish(store, project, only=("segment:5:99",), **args)
    # Going back to an earlier revision is an edit like any other.
    project.restore(workspace, 0, expected_head=2, dry_run=False)
    confirm(store, project, workspace=workspace, expected_head=3)
    assert store.load_chapter(5).segments[0].target == "A"


def test_somebody_elses_later_edit_still_conflicts(editing):
    store, project, workspace = editing
    confirm(store, project, workspace=workspace, expected_head=1)
    chapter = store.load_chapter(5)
    chapter.segments[0].target = "User edit"
    store.save_chapter(chapter)
    # Leaving the location alone does not bring the published text back.
    args = edit(project, workspace, 1, retarget("Other", 9))
    assert [row["id"] for row in publish(store, project, **args)["changes"]] == ["segment:5:9"]
    args = edit(project, workspace, 2, retarget("Mine"))
    [conflict] = publish(store, project, **args)["conflicts"]
    assert conflict["before"] == "User edit" and conflict["after"] == "Mine"


def test_undo_moves_the_common_version_back(editing):
    store, project, workspace = editing
    first = confirm(store, project, workspace=workspace, expected_head=1)
    undone = confirm(store, project, undo=first["publication"])
    args = edit(project, workspace, 1, retarget("Second"))
    assert not publish(store, project, **args)["conflicts"]
    confirm(store, project, undo=undone["publication"])
    assert store.load_chapter(5).segments[0].target == ""
    confirm(store, project, **args)
    assert store.load_chapter(5).segments[0].target == "Second"


def test_a_fork_publishes_what_it_inherited(editing):
    store, project, workspace = editing
    fork = project.create("Fork", parent=workspace, revision=1)["workspace"]
    inherited = publish(store, project, workspace=fork, expected_head=0)
    assert (
        inherited["changes"]
        == publish(store, project, workspace=workspace, expected_head=1)["changes"]
    )
    # Publishing the shared revision counts for both; a later one of the parent does not.
    confirm(store, project, workspace=workspace, expected_head=1)
    assert not publish(store, project, workspace=fork, expected_head=0)["changes"]
    args = edit(project, fork, 0, retarget("Fork"))
    assert not publish(store, project, **args)["conflicts"]
    confirm(store, project, **edit(project, workspace, 1, retarget("Parent")))
    [conflict] = publish(store, project, **args)["conflicts"]
    assert conflict["before"] == "Parent" and conflict["after"] == "Fork"


def test_republishing_a_term_keeps_the_projects_other_fields(editing):
    store, project, workspace = editing
    rename = {"op": "glossary.update", "source": "Ben", "target": "Second"}
    args = edit(project, workspace, 1, rename)
    with store.lock():
        store._replace_terms([{**vars(t), "note": "Official"} for t in store.all_terms()])
    only = ("term:Ben",)
    confirm(store, project, only=only, **args)
    args = edit(project, workspace, 2, {**rename, "target": "Third"})
    confirm(store, project, only=only, **args)
    [ben] = [term for term in store.all_terms() if term.source == "Ben"]
    assert (ben.target, ben.note) == ("Third", "Official")

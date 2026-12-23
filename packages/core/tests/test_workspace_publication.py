import pytest
from wenyi_core.editing import EditPlan, Workspaces
from wenyi_core.editing.execution import report
from wenyi_core.editing.publication import publications, publish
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

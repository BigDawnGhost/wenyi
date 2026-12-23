"""Render a fixed workspace revision, or run the built-in workflow in private state."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Literal

from .. import BookExport
from ..config import Config
from ..files.export_paths import NumberedOutput
from ..files.source_hash import source_sha256
from ..storage.run_store import ExportSnapshotStore
from ..storage.workspace import WorkspaceStorage
from .review import capture_review
from .snapshot import Book, digest, load_object
from .workspace import Workspaces


def export(
    project: Workspaces,
    source: str,
    workspace: str,
    revision: int,
    output: str,
    config: Config,
    *,
    bilingual: bool,
    mono: bool,
) -> dict:
    if not mono and not bilingual:
        raise ValueError("Select at least one edition")
    book = project.read(workspace, revision)
    book.require_book()
    if Path(output).resolve().is_relative_to(Path(config.state_dir).resolve()):
        raise ValueError("Choose an output outside the state directory")
    fmt = Path(output).suffix.lower().lstrip(".")
    fmt = "markdown" if fmt == "md" else fmt
    if fmt == "pdf":
        raise ValueError("Workspace previews cannot invoke a PDF bridge")
    state = ExportSnapshotStore(project.store.run_dir, book.manifest, book.chapters)
    destination = NumberedOutput(output, lambda *_: None)
    outputs = []
    for paired in ([False] if mono else []) + ([True] if bilingual else []):
        edition = BookExport(
            state,
            source,
            format=fmt,
            bilingual=paired,
            source_first=paired and config.output.bilingual_order == "source_first",
            preserve_source_style=paired and config.output.bilingual_preserve_source_style,
            about_page=config.output.about_page,
        )
        edition.check(output)

        def render(path: str) -> str:
            result = edition.write(path)
            if source_sha256(source) != project.identity["source_sha256"]:
                raise ValueError("Source changed during workspace export")
            return result

        outputs.append(destination.publish(render, bilingual=paired, include_bilingual=bilingual))
    return {"workspace": workspace, "revision": revision, "outputs": outputs}


def _seed(store: WorkspaceStorage, book: Book) -> None:
    """Materialize once. An interrupted initialization can be safely repeated."""
    with store.lock():
        if store.exists():
            return
        store.begin_initialization(book.manifest["source_sha256"])
        for chapter in book.chapters.values():
            store.save_chapter(chapter)
        store.seed_terms([t for t in book.terms.values() if t is not None])
        if book.analysis is not None:
            store.save_analysis(book.analysis)
        if book.contexts is not None:
            store.save_annotation_contexts(book.contexts)
        for key, value in book.policies.items():
            if not key.startswith("language-policies/"):
                raise ValueError("Invalid language policy reference")
            store.write_artifact(key, value)
        for checkpoint in book.checkpoints:
            store.log_event("batch_glossary_extracted", **checkpoint)
        store.save_manifest(book.manifest)
        store.finish_initialization()


def run(
    storage: WorkspaceStorage,
    project: Workspaces,
    source: str,
    workspace: str,
    expected_head: int,
    stage: Literal["translate", "review"],
    config: Config,
    *,
    chapter: int | None = None,
    until_chapter: int | None = None,
    autofix: bool = False,
) -> dict:
    """Reopen the same private checkpoints on retry. Never move usage back on restore."""
    if stage == "review" and (chapter is not None or until_chapter is not None):
        raise ValueError("Review requires the whole book")
    if stage == "translate" and autofix:
        raise ValueError("Autofix requires Review")
    if chapter is not None and until_chapter is not None:
        raise ValueError("Choose either a single chapter or a stopping chapter")
    project.check_head(workspace, expected_head)
    book = project.read(workspace, expected_head)
    book.require_book()
    limit = chapter if chapter is not None else until_chapter
    if limit is not None and limit not in book.chapters:
        raise ValueError("Unknown chapter")
    config.pipeline.review_autofix = autofix
    config.pipeline.review = stage == "review"
    request = {
        "workspace": workspace,
        "parent": expected_head,
        "stage": stage,
        "chapter": chapter,
        "until_chapter": until_chapter,
        "autofix": autofix,
    }
    run_id = digest({**request, "config": config.model_dump(mode="json")})
    with closing(storage.workflow_store(run_id, create=True)) as branch, branch.workflow_lock():
        project.check_head(workspace, expected_head)
        _seed(branch, book)
        attempt_key = f"workspace-attempts/{workspace}/{run_id}.json"
        if storage.read_artifact(attempt_key) is None:
            storage.write_artifact(attempt_key, {**request, "run": run_id})
        from ..pipeline.workflow import _private_runner

        engine = _private_runner(config, branch)
        with engine.client.interrupt_scope():
            if stage == "review":
                engine.run_review(source)
            elif until_chapter is not None:
                for ci in book.chapters:
                    if ci <= until_chapter and ci in branch.pending_chapters():
                        engine.run(source, only_chapter=ci)
                if not branch.pending_chapters():
                    # Resume pending title work after a stop just past the last chapter.
                    engine.run(source)
            else:
                engine.run(source, only_chapter=chapter)
        if source_sha256(source) != project.identity["source_sha256"]:
            raise ValueError("Source changed during the workspace run")
        with branch.lock():
            updated = Book.capture(branch)
            updated.decisions = book.decisions
            result = branch.load_latest_review_result()
            updated.review = capture_review(branch, result) if result else book.review
        result = project.save_run(
            workspace, expected_head, updated, run_id, stage + (" + Autofix" if autofix else "")
        )
        return {**result, "usage": branch.load_usage()}


def attempts(storage: WorkspaceStorage, project: Workspaces, workspace: str) -> list[dict]:
    """Keep usage visible even after interruption, competing edits or a later restore."""
    completed = {
        row["run"]: row["revision"] for row in project.history(workspace) if row.get("run")
    }
    result = []
    for key in storage.list_artifacts(f"workspace-attempts/{workspace}/"):
        if not key.endswith(".json"):
            continue
        request = storage.read_artifact(key)
        if not isinstance(request, dict) or request.get("workspace") != workspace:
            raise ValueError("Invalid workspace run descriptor")
        with closing(storage.workflow_store(request["run"])) as branch:
            result.append(
                {**request, "revision": completed.get(request["run"]), "usage": branch.load_usage()}
            )
    return result


def report(storage: WorkspaceStorage, project: Workspaces, workspace: str, revision: int) -> dict:
    if revision < 0:
        raise ValueError("Unknown revision")
    history = project.history(workspace)
    if revision == 0:
        ref = history[0].get("review_snapshot")
        return {
            "origin": "historical_baseline",
            "review": load_object(storage, ref) if ref else None,
        }
    if revision >= len(history) or not (run_id := history[revision].get("run")):
        raise ValueError("Select a workflow revision from history")
    with closing(storage.workflow_store(run_id)) as branch:
        if not branch.exists():
            raise ValueError("Workspace run not found")
        return {
            "run": run_id,
            "usage": branch.load_usage(),
            "review": branch.load_latest_review_result(),
            "conflicts": branch.workflow_conflicts(),
        }

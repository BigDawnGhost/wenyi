"""Plan and explicitly publish a three-way merge. Review is never the author."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone

from ..models.document import Chapter, Segment
from ..models.glossary import GlossaryTerm
from ..review.run_store import ReviewRunStore
from ..storage.workspace import PUBLICATIONS, WorkspaceStorage
from .operations import paragraph_bounds
from .query import describe
from .snapshot import Book, digest, segment_id
from .workspace import Workspaces


def _images(before: Book, after: Book) -> dict:
    images = {}
    for key, old, new in [
        ("manifest", before.manifest, after.manifest),
        (
            "terms",
            [asdict(t) for t in before.terms.values() if t],
            [asdict(t) for t in after.terms.values() if t],
        ),
    ]:
        if old != new:
            images[key] = {"before": old, "after": new}
    for ci, chapter in after.chapters.items():
        if chapter != before.chapters[ci]:
            images[f"chapter:{ci}"] = {
                "before": before.chapters[ci].model_dump(mode="json"),
                "after": chapter.model_dump(mode="json"),
            }
    return images


def _overlay(book: Book, record: dict, side: str) -> Book:
    """Replace the published parts of a book with their content before or after."""
    for key, pair in record["images"].items():
        image = pair[side]
        if key == "terms":
            book.terms = {t["source"]: GlossaryTerm(**t) for t in image}
        elif key == "manifest":
            book.manifest = image
        else:
            chapter = Chapter.model_validate(image)
            book.chapters[chapter.index] = chapter
    return book


def _reverse(live: Book, record: dict) -> tuple[Book, Book]:
    """Undo only the published delta, preserving later edits to unrelated locations."""
    return _overlay(deepcopy(live), record, "after"), _overlay(deepcopy(live), record, "before")


def _exchanged(store: WorkspaceStorage, project: Workspaces, workspace: str) -> dict[str, object]:
    """Return every location as the workspace and the project last had it in common.

    That is the original baseline until the workspace, or the revision it was forked from,
    publishes a location or has that publication undone. Everything else stays where it was,
    so an edit somebody else made in the meantime still conflicts.
    """
    lineage = project.lineage(workspace)
    baseline = project.read(lineage[-1][0], 0)
    baseline.require_book()
    cells = baseline.cells()
    shared = dict(lineage)
    records = _records(store)
    by_id = dict(records)
    for _, record in records:
        origin = record
        while origin["undo"] is not None:
            origin = by_id.get(origin["undo"]) or store.publication(origin["undo"])
        if origin["revision"] > shared.get(origin["workspace"], -1):
            continue
        before, after = (_overlay(Book({}), record, side).cells() for side in ("before", "after"))
        for key in dict.fromkeys([*before, *after]):
            old, new = before.get(key), after.get(key)
            if old == new:
                continue
            known = cells.get(key)
            if (
                key.startswith("term:")
                and isinstance(old, dict)
                and isinstance(new, dict)
                and isinstance(known, dict)
            ):
                # The project's own changes to other fields of the term were not exchanged.
                new = {**known, **{f: value for f, value in new.items() if value != old[f]}}
            cells[key] = new  # None keeps the place, so that previews list rows in one order.
    return cells


def _terms(cells: dict[str, object]) -> dict[str, object]:
    return {k: value for k, value in cells.items() if k.startswith("term:") and value is not None}


def _merge(
    old: dict[str, object], live: Book, proposal: Book, selected: set[str], *, reversing: bool
) -> tuple[Book, dict]:
    current, new = live.cells(), proposal.cells()
    merged = deepcopy(live)
    titles = merged.titles()
    segments = {segment_id(ci, s.index): s for ci, s in merged.segments()}
    changes, conflicts, warnings = [], [], []
    changed = [k for k in dict.fromkeys([*old, *new]) if old.get(k) != new.get(k)]
    # A selected location may already be published; there is nothing left to do for it.
    if unknown := selected - {*old, *current, *new}:
        raise ValueError(f"Selection contains unknown locations: {', '.join(sorted(unknown))}")
    if any(key.startswith("status:") for key in selected):
        raise ValueError("Chapter completion requires a full merge")
    if selected:
        # An edit may move a sentence from one slice of a paragraph into the next.
        for ci, chapter in proposal.chapters.items():
            for start, end in paragraph_bounds(chapter.segments):
                keys = {segment_id(ci, s.index) for s in chapter.segments[start:end]}
                if not selected.isdisjoint(keys):
                    selected = selected | keys
    for key in changed:
        if selected and key not in selected:
            continue
        past, now, requested = old.get(key), current.get(key), new.get(key)
        if now == requested:
            continue
        concurrent = now != past
        if (
            key.startswith("term:")
            and isinstance(past, dict)
            and isinstance(now, dict)
            and isinstance(requested, dict)
        ):
            changed_fields = {field for field in requested if requested[field] != past[field]}
            concurrent = any(
                now[field] not in (past[field], requested[field]) for field in changed_fields
            )
            requested = {**now, **{field: requested[field] for field in changed_fields}}
            if now == requested:
                continue
        if concurrent or (key not in current and not key.startswith("term:")):
            conflicts.append({**describe(key, now, requested), "reason": "concurrent_edit"})
            continue
        if key.startswith("term:"):
            source = key.removeprefix("term:")
            if any(
                isinstance(v, dict) and v.get("status") == "conflict"
                for v in (past, now, requested)
            ):
                conflicts.append({**describe(key, now, requested), "reason": "unresolved_term"})
                continue
            merged.terms[source] = (
                GlossaryTerm(**requested) if isinstance(requested, dict) else None
            )
            if isinstance(now, dict) and (
                not isinstance(requested, dict) or now["target"] != requested["target"]
            ):
                warnings.append({"id": key, "reason": "check_existing_translations"})
        elif key.startswith("status:"):
            ci = int(key.split(":")[1])
            if requested == "done" and any(
                s.target is None for s in proposal.chapters[ci].text_segments
            ):
                raise ValueError("Cannot mark an incomplete chapter done")
            titles[f"chapter:{ci}"]["status"] = requested
        elif key.startswith("metadata:"):
            name = key.removeprefix("metadata:")
            meta = merged.manifest.setdefault("meta", {})
            if requested is None:
                meta.pop(name, None)
            else:
                meta[name] = requested
        elif key in segments:
            proposed = Segment.model_validate(requested)
            existing = segments[key]
            if (existing.index, existing.source, existing.anchor, existing.cont) != (
                proposed.index,
                proposed.source,
                proposed.anchor,
                proposed.cont,
            ):
                raise ValueError("Cannot merge changed segment identity")
            existing.target = proposed.target
            existing.target_before_polish = proposed.target_before_polish
            existing.meta = proposed.meta
        elif key in titles:
            if requested is None:
                titles[key].pop("title_translated", None)
            else:
                titles[key]["title_translated"] = requested
        else:
            raise ValueError(f"Missing location: {key}")
        changes.append(describe(key, now, requested))

    # Keep insertion order when undo restores a term to a previously occupied position.
    if reversing and any(
        k not in live.terms and merged.terms.get(k) is not None for k in proposal.terms
    ):
        merged.terms = {
            k: merged.terms[k] for k in proposal.terms if k in merged.terms
        } | merged.terms
    if any(row["id"].startswith("segment:") for row in changes) and _terms(old) != _terms(current):
        warnings.append({"reason": "glossary_changed_since_branch"})
    for ci, chapter in merged.chapters.items():
        if (
            titles[f"chapter:{ci}"].get("status") == "done"
            and any(s.target is None for s in chapter.text_segments)
            and chapter != live.chapters[ci]
        ):
            conflicts.append({"id": f"chapter:{ci}", "reason": "incomplete_chapter"})
    return merged, {"changes": changes, "conflicts": conflicts, "warnings": warnings}


def _records(store: WorkspaceStorage) -> list[tuple[str, dict]]:
    """Load the complete publications, oldest first."""
    names = [
        key.removeprefix(PUBLICATIONS).removesuffix(".json")
        for key in store.list_artifacts(PUBLICATIONS)
        if key.endswith(".json")
    ]
    records = [(name, store.publication(name)) for name in names]
    return sorted(records, key=lambda item: item[1]["created_at"])


def publications(store: WorkspaceStorage) -> list[dict]:
    return [
        {"publication": publication, **{k: v for k, v in record.items() if k != "images"}}
        for publication, record in _records(store)
    ]


def publish(
    store: WorkspaceStorage,
    project: Workspaces,
    *,
    workspace: str | None = None,
    expected_head: int | None = None,
    undo: str | None = None,
    only: tuple[str, ...] = (),
    confirm: str | None = None,
) -> dict:
    """Bind approval to exact contents, selected objects, and both versions."""
    with store.lock():
        for review_id in ReviewRunStore.list_review_ids(store):
            prefix = f"reviews/{review_id}/"
            if not isinstance(store.read_artifact(prefix + "result.json"), dict):
                continue
            index = store.read_artifact(prefix + "autofix/index.json")
            if isinstance(index, dict) and index.get("status") == "applying":
                raise ValueError("Finish pending Review Autofix before publishing workspace edits")
            break
        live = Book.capture(store)
        if undo is not None:
            record = store.publication(undo)
            if record["source_sha256"] != project.identity["source_sha256"]:
                raise ValueError("Publication belongs to another book")
            published, proposal = _reverse(live, record)
            base = published.cells()
        else:
            if workspace is None or expected_head is None:
                raise ValueError("A workspace and expected head are required")
            project.check_head(workspace, expected_head)
            base = _exchanged(store, project, workspace)
            proposal = project.read(workspace, expected_head)
        merged, result = _merge(base, live, proposal, set(only), reversing=undo is not None)
        images = _images(live, merged)
        request = {
            "workspace": workspace,
            "revision": expected_head,
            "undo": undo,
            "source_sha256": project.identity["source_sha256"],
            "images": images,
        }
        approval = digest(
            {"request": request, "live": digest(live.cells()), "selected": sorted(only)}
        )
        if confirm is None:
            return {**result, "approval": approval if images and not result["conflicts"] else None}
        if confirm != approval or result["conflicts"] or not images:
            raise ValueError("Merge not approved or project changed. Preview again.")
        with store.state_lock():
            if workspace is not None and expected_head is not None:
                project.check_head(workspace, expected_head)
            if live != Book.capture(store):
                raise ValueError("Project changed during publication. Preview again.")
            publication = store.publish(
                {**request, "created_at": datetime.now(timezone.utc).isoformat()}
            )
        return {**result, "publication": publication}

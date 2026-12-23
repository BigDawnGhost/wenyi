"""Plan and explicitly publish a three-way merge. Review is never the author."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone

from ..models.document import Segment
from ..models.glossary import GlossaryTerm
from ..review.run_store import ReviewRunStore
from ..storage.workspace import PUBLICATIONS, WorkspaceStorage
from .operations import paragraph_bounds
from .query import describe
from .snapshot import Book, digest, segment_id
from .workspace import Workspaces

_SIDES = ("before", "after")


def _images(before: Book, after: Book) -> dict:
    """Record what a publication changes, down to the segment: a chapter can be most of a book."""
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
    apart = _apart(before, after)
    old, new = (_segments(book, apart) for book in (before, after))
    for key, segment in new.items():
        images[key] = {
            "before": old[key].model_dump(mode="json"),
            "after": segment.model_dump(mode="json"),
        }
    return images


def _overlay(book: Book, record: dict, side: str) -> Book:
    """Replace the published parts of a book with their content before or after."""
    segments: dict[int, dict[int, Segment]] = defaultdict(dict)
    for key, pair in record["images"].items():
        image = pair[side]
        if key == "terms":
            book.terms = {t["source"]: GlossaryTerm(**t) for t in image}
        elif key == "manifest":
            book.manifest = image
        else:
            segment = Segment.model_validate(image)
            segments[int(key.split(":")[1])][segment.index] = segment
    _replace(book, segments)
    return book


def _replace(book: Book, segments: dict[int, dict[int, Segment]]) -> None:
    """Exchange some segments of a branched book and share all others."""
    for ci, changed in segments.items():
        chapter = book.chapters[ci]
        rows = [changed.get(segment.index, segment) for segment in chapter.segments]
        book.chapters[ci] = chapter.model_copy(update={"segments": rows})


def _reverse(live: Book, record: dict) -> tuple[Book, Book]:
    """Undo only the published delta, preserving later edits to unrelated locations."""
    return _overlay(live.branch(), record, "after"), _overlay(live.branch(), record, "before")


def _apart(live: Book, proposal: Book) -> set[str]:
    """Name the segments two books do not share. Only these can need a merge."""
    result = set()
    for ci, chapter in proposal.chapters.items():
        if chapter is live.chapters[ci]:
            continue
        rows = {segment.index: segment for segment in live.chapters[ci].segments}
        if len({s.index for s in chapter.segments}) < len(chapter.segments):
            raise ValueError("Duplicate segment identity")
        result |= {
            segment_id(ci, segment.index)
            for segment in chapter.segments
            if rows.get(segment.index) is not segment
        }
    return result


def _segments(book: Book, keys: set[str]) -> dict[str, Segment]:
    """Return some segments in reading order."""
    return {key: s for ci, s in book.segments() if (key := segment_id(ci, s.index)) in keys}


def _cells(book: Book, keys: set[str]) -> dict[str, object]:
    """Describe the named segments and everything outside the segments."""
    segments = _segments(book, keys)
    return book.facts() | {key: s.model_dump(mode="json") for key, s in segments.items()}


def _exchange(
    store: WorkspaceStorage,
    project: Workspaces,
    workspace: str,
    cells: dict[str, object],
    keys: set[str],
) -> None:
    """Move locations of the baseline to what workspace and project last had in common.

    That changes when the workspace, or the revision it was forked from, publishes a location
    or has that publication undone. Everything else stays where it was, so an edit somebody
    else made in the meantime still conflicts.
    """
    shared = dict(project.lineage(workspace))
    records = _records(store)
    by_id = dict(records)
    for _, record in records:
        origin = record
        while origin["undo"] is not None:
            origin = by_id.get(origin["undo"]) or store.publication(origin["undo"])
        if origin["revision"] > shared.get(origin["workspace"], -1):
            continue
        images = {k: v for k, v in record["images"].items() if k in ("manifest", "terms")}
        before, after = (_overlay(Book({}), {"images": images}, s).facts() for s in _SIDES)
        for key in record["images"].keys() & keys:
            pair = record["images"][key]
            before[key], after[key] = (
                Segment.model_validate(pair[side]).model_dump(mode="json") for side in _SIDES
            )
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


def _terms(cells: dict[str, object]) -> dict[str, object]:
    return {k: value for k, value in cells.items() if k.startswith("term:") and value is not None}


def _paragraphs(book: Book, selected: set[str]) -> set[str]:
    """Add the other slices: an edit may move a sentence from one slice into the next."""
    result = set(selected)
    for ci, chapter in book.chapters.items():
        for start, end in paragraph_bounds(chapter.segments):
            keys = {segment_id(ci, segment.index) for segment in chapter.segments[start:end]}
            if not selected.isdisjoint(keys):
                result |= keys
    return result


def _merge(
    old: dict[str, object],
    live: Book,
    proposal: Book,
    keys: set[str],
    selected: set[str],
    *,
    reversing: bool,
) -> tuple[Book, dict]:
    """Merge three versions. ``keys`` names the segments that all three describe."""
    current, new = _cells(live, keys), _cells(proposal, keys)
    merged = live.branch()
    merged.manifest = deepcopy(live.manifest)
    titles = merged.titles()
    segments, proposed = _segments(live, keys), _segments(proposal, keys)
    replaced: dict[int, dict[int, Segment]] = defaultdict(dict)
    changes, conflicts, warnings = [], [], []
    changed = [k for k in dict.fromkeys([*old, *new]) if old.get(k) != new.get(k)]
    # A selected location may already be published; there is nothing left to do for it.
    unknown = selected - {*old, *current, *new}
    if unknown and (unknown := unknown - {segment_id(ci, s.index) for ci, s in live.segments()}):
        raise ValueError(f"Selection contains unknown locations: {', '.join(sorted(unknown))}")
    if any(key.startswith("status:") for key in selected):
        raise ValueError("Chapter completion requires a full merge")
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
            existing, wanted = segments[key], proposed[key]
            if (existing.index, existing.source, existing.anchor, existing.cont) != (
                wanted.index,
                wanted.source,
                wanted.anchor,
                wanted.cont,
            ):
                raise ValueError("Cannot merge changed segment identity")
            replaced[int(key.split(":")[1])][existing.index] = existing.model_copy(
                update={
                    "target": wanted.target,
                    "target_before_polish": wanted.target_before_polish,
                    "meta": wanted.meta,
                }
            )
        elif key in titles:
            if requested is None:
                titles[key].pop("title_translated", None)
            else:
                titles[key]["title_translated"] = requested
        else:
            raise ValueError(f"Missing location: {key}")
        changes.append(describe(key, now, requested))
    _replace(merged, replaced)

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
            and chapter is not live.chapters[ci]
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
            common, proposal = _reverse(live, record)
        else:
            if workspace is None or expected_head is None:
                raise ValueError("A workspace and expected head are required")
            project.check_head(workspace, expected_head)
            common = project.read(project.lineage(workspace)[-1][0], 0)
            common.require_book()
            proposal = project.read(workspace, expected_head)
            live.adopt(common, proposal)
        keys = _apart(live, proposal)
        selected = _paragraphs(proposal, set(only)) if only else set()
        if selected:
            keys &= selected
        base = _cells(common, keys)
        if undo is None and workspace is not None:
            _exchange(store, project, workspace, base, keys)
        merged, result = _merge(base, live, proposal, keys, selected, reversing=undo is not None)
        images = _images(live, merged)
        request = {
            "workspace": workspace,
            "revision": expected_head,
            "undo": undo,
            "source_sha256": project.identity["source_sha256"],
            "images": images,
        }
        approval = digest(
            {"request": request, "live": project.fingerprint(live), "selected": sorted(only)}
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

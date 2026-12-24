"""Append-only workspaces. Official publication is a separate, gated service."""

from __future__ import annotations

import re
from dataclasses import asdict
from datetime import datetime, timezone
from uuid import uuid4

from ..errors import ArtifactCorrupt
from ..models.document import Chapter
from ..storage.protocol import Storage
from .models import WORKSPACE_ID, EditPlan, Revision, TermEdit
from .operations import apply_edits
from .query import differences, position_warnings, segment_info, title_groups
from .review import capture_review
from .snapshot import Book, digest, load_object, save_object

_ROOT = "workspaces/v1/"


class Workspaces:
    """Serve a verified project using immutable baselines and sparse revisions."""

    def __init__(
        self,
        store: Storage,
        source_sha256: str,
        views: dict[tuple[str, int], Book] | None = None,
    ):
        """``views`` keeps the last revision viewed or committed for later sessions."""
        self.store = store
        self._views = {} if views is None else views
        # Checked once per session. Saved revisions and content objects never change.
        self._records: dict[tuple[str, int], Revision] = {}
        self._chapters: dict[str, Chapter] = {}
        if not store.exists():
            raise ValueError("No initialized project. Run prepare or translate first.")
        manifest = store.load_manifest()
        if manifest.get("source_sha256") != source_sha256:
            raise ValueError("Project source does not match the input")
        self.identity = {
            key: manifest[key] for key in ("source_sha256", "source_lang", "target_lang")
        }

    def create(self, name: str, *, parent: str | None = None, revision: int | None = None) -> dict:
        with self.store.lock():
            if parent is None and revision is not None:
                raise ValueError("A fork revision requires a parent workspace")
            if parent is not None and revision is None:
                revision = self._head(parent)
            book = self.read(parent, revision) if parent is not None else Book.capture(self.store)
            review = None if parent is not None else self.store.load_latest_review_result()
            if review:
                book.review = capture_review(self.store, review)
            snapshot = {"identity": self.identity, **book.freeze(self.store)}
            ref = digest(snapshot)
            key = f"workspace-bases/v1/{ref}.json"
            initial = Revision(
                workspace=uuid4().hex,
                revision=0,
                created_at=datetime.now(timezone.utc).isoformat(),
                summary=name,
                baseline=ref,
                review_snapshot=save_object(self.store, review) if review else None,
                parent=parent,
                parent_revision=revision,
            )
            saved = self.store.read_artifact(key)
            if saved is None:
                self.store.write_artifact(key, snapshot)
            elif saved != snapshot:
                raise ArtifactCorrupt("Workspace baseline does not match its digest")
            self._append(initial)
            return initial.info()

    def _head(self, workspace: str) -> int:
        if not re.fullmatch(WORKSPACE_ID, workspace):
            raise ValueError("Invalid workspace ID")
        prefix = f"{_ROOT}{workspace}/"
        keys = {key for key in self.store.list_artifacts(prefix) if key.endswith(".json")}
        if any(f"{prefix}{i}.json" not in keys for i in range(len(keys))):
            raise ArtifactCorrupt("Non-contiguous workspace history")
        return len(keys) - 1

    def _append(self, record: Revision) -> None:
        # Never hold the short lock while reading a baseline or evaluating a plan.
        with self.store.state_lock():
            manifest = self.store.load_manifest()
            if any(manifest.get(k) != v for k, v in self.identity.items()):
                raise ValueError("Project identity changed. Reopen the original project.")
            if self._head(record.workspace) != record.revision - 1:
                raise ValueError("Workspace head changed. Inspect history before retrying.")
            self.store.write_artifact(
                f"{_ROOT}{record.workspace}/{record.revision}.json",
                record.model_dump(exclude_unset=True),
            )

    def _read_revision(self, workspace: str, number: int) -> Revision:
        if (record := self._records.get((workspace, number))) is None:
            value = self.store.read_artifact(f"{_ROOT}{workspace}/{number}.json")
            record = Revision.model_validate(value)
            if record.workspace != workspace or record.revision != number:
                raise ArtifactCorrupt("Workspace revision identity mismatch")
            self._records[workspace, number] = record
        return record

    def _history(self, workspace: str) -> list[Revision]:
        head = self._head(workspace)
        if head < 0:
            raise ValueError("Workspace not found")
        return [self._read_revision(workspace, i) for i in range(head + 1)]

    def list_workspaces(self) -> list[dict]:
        result = []
        for key in self.store.list_artifacts(_ROOT):
            if key.endswith("/0.json"):
                workspace = key.removeprefix(_ROOT).removesuffix("/0.json")
                head = self._head(workspace)
                initial = self._read_revision(workspace, 0)
                latest = self._read_revision(workspace, head)
                result.append(
                    {
                        "id": workspace,
                        "name": initial.summary,
                        "revision": head,
                        "created_at": initial.created_at,
                        "discarded": latest.discarded,
                    }
                )
        return result

    def history(self, workspace: str) -> list[dict]:
        return [record.info() for record in self._history(workspace)]

    def lineage(self, workspace: str) -> list[tuple[str, int]]:
        """List the workspace and those it was forked from, each up to the revision it shares."""
        result = [(workspace, self._head(workspace))]
        while (record := self._read_revision(result[-1][0], 0)).parent is not None:
            assert record.parent_revision is not None
            result.append((record.parent, record.parent_revision))
        return result

    def _baseline(self, record: Revision, *, terms_only: bool = False) -> Book:
        snapshot = self.store.read_artifact(f"workspace-bases/v1/{record.baseline}.json")
        if (
            not isinstance(snapshot, dict)
            or snapshot.get("identity") != self.identity
            or digest(snapshot) != record.baseline
        ):
            raise ArtifactCorrupt("Missing or mismatched workspace baseline")
        return Book.thaw(self.store, snapshot, terms_only=terms_only, known=self._chapters)

    def _view(
        self, base: Book, records: list[Revision], number: int, *, terms_only: bool = False
    ) -> Book:
        if not 0 <= number < len(records):
            raise ValueError("Unknown workspace revision")
        edits = []
        book = None
        while number:
            record = records[number]
            if record.result is not None:
                book = Book.thaw(
                    self.store,
                    load_object(self.store, record.result),
                    terms_only=terms_only,
                    known=self._chapters,
                )
                break
            if record.restore is not None:
                number = record.restore
            else:
                edits.append(record)
                number -= 1
        if book is None:
            book = base.branch()
        for record in reversed(edits):
            apply_edits(book, record.operations, terms_only=terms_only)
        return book

    def read(self, workspace: str, revision: int | None = None) -> Book:
        """Load a revision the caller owns, checking every stored object."""
        records = self._history(workspace)
        number = records[-1].revision if revision is None else revision
        return self._view(self._baseline(records[0]), records, number)

    def fingerprint(self, book: Book) -> str:
        """Digest all content, naming chapters this session has read by their known digest."""
        known = {id(chapter): ref for ref, chapter in self._chapters.items()}
        chapters = [
            known.get(id(chapter)) or digest(chapter.model_dump(mode="json"))
            for chapter in book.chapters.values()
        ]
        return digest({"facts": book.facts(), "chapters": chapters})

    def view(self, workspace: str, revision: int) -> Book:
        """Share a revision for reading. History is append-only, so it cannot become stale."""
        book = self._views.get((workspace, revision))
        return book or self._share(workspace, revision, self.read(workspace, revision))

    def _share(self, workspace: str, revision: int, book: Book) -> Book:
        self._views.clear()  # Editing goes forward; one whole book is enough to keep.
        self._views[workspace, revision] = book
        return book

    def check_head(self, workspace: str, expected: int) -> None:
        if expected < 0 or self._head(workspace) != expected:
            raise ValueError("Workspace head changed. Inspect history before retrying.")
        if self._read_revision(workspace, expected).discarded:
            raise ValueError("Workspace discarded. Restore an earlier revision first.")

    def save_run(self, workspace: str, expected: int, book: Book, run: str, summary: str) -> dict:
        record = Revision(
            workspace=workspace,
            revision=expected + 1,
            created_at=datetime.now(timezone.utc).isoformat(),
            summary=summary,
            result=save_object(self.store, book.freeze(self.store)),
            run=run,
        )
        self._append(record)
        return record.info()

    def discard(self, workspace: str, expected: int) -> dict:
        self.check_head(workspace, expected)
        record = Revision(
            workspace=workspace,
            revision=expected + 1,
            created_at=datetime.now(timezone.utc).isoformat(),
            summary="Discard workspace",
            discarded=True,
        )
        self._append(record)
        return record.info()

    def handoff(self, workspace: str, revision: int) -> dict:
        book = self.read(workspace, revision)
        book.require_book()
        return {
            "kind": "wenyi.workspace",
            "version": 1,
            "workspace": workspace,
            "revision": revision,
            **self.identity,
            "segments": [segment_info(ci, s) for ci, s in book.segments()],
            "titles": title_groups(book),
            "terms": [asdict(t) for t in book.terms.values() if t],
            "review": book.review,
            "decisions": book.decisions,
            "history": [row for row in self.history(workspace) if row["revision"] <= revision],
        }

    def apply(self, plan: EditPlan, *, dry_run: bool) -> dict:
        return self._submit(plan, dry_run)

    def restore(self, workspace: str, number: int, *, expected_head: int, dry_run: bool) -> dict:
        record = Revision(
            workspace=workspace,
            revision=expected_head + 1,
            created_at=datetime.now(timezone.utc).isoformat(),
            summary=f"Restore revision {number}",
            restore=number,
        )
        return self._submit(record, dry_run)

    def _submit(self, request: EditPlan | Revision, dry_run: bool) -> dict:
        head = self._head(request.workspace)
        if head < 0:
            raise ValueError("Workspace not found")
        expected = request.base_revision if isinstance(request, EditPlan) else request.revision - 1
        if head != expected:
            raise ValueError("Workspace head changed. Inspect history before retrying.")
        terms_only = bool(request.operations) and all(
            isinstance(edit, TermEdit) for edit in request.operations
        )
        before = self._views.get((request.workspace, head))
        # Earlier records may state a whole translation each. The held revision has them all.
        records = base = None
        if before is None or isinstance(request, Revision):
            records = self._history(request.workspace)
            base = self._baseline(records[0], terms_only=terms_only)
        if before is None:
            assert records is not None and base is not None
            before = self._view(base, records, head, terms_only=terms_only)
            if not terms_only:
                self._share(request.workspace, head, before)
        if isinstance(request, Revision):
            record = request
            assert record.restore is not None and records is not None and base is not None
            after = self._view(base, records, record.restore)
        else:
            if self._read_revision(request.workspace, head).discarded:
                raise ValueError("Workspace discarded. Restore an earlier revision first.")
            record = Revision(
                workspace=request.workspace,
                revision=head + 1,
                created_at=datetime.now(timezone.utc).isoformat(),
                summary=request.summary,
                operations=request.operations,
            )
            after = before.branch()
            apply_edits(after, record.operations)
        changes = differences(before, after)
        if not dry_run:
            self._append(record)
            if after.manifest:
                self._share(record.workspace, record.revision, after)
        return {
            "workspace": record.workspace,
            "head": head if dry_run else record.revision,
            "dry_run": dry_run,
            "changes": changes,
            "warnings": [] if terms_only else position_warnings(before, after),
        }

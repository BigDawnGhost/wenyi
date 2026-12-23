"""Pre-prepare source revisions, independent of translated project identity."""

from __future__ import annotations

from base64 import b64decode, b64encode
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Iterator
from weakref import finalize

from ..errors import ArtifactCorrupt
from ..files.export_paths import NumberedOutput
from ..files.source_hash import source_sha256
from ..formats.edit.epub import (
    inspect_epub,
    patch_members,
    render_epub,
    validate_epub,
)
from ..formats.edit.verification import compare_epub, edit_changes, unexpected_members
from ..storage.file import FileStorage
from .models import SourcePlan
from .snapshot import digest, load_object, save_object


class SourceRevisions:
    def __init__(self, source: str, state_dir: str | None):
        if state_dir is None:
            temporary = TemporaryDirectory()
            finalize(self, temporary.cleanup)
            state_dir = temporary.name
        self.source = source
        self.digest = source_sha256(source)
        self.root = Path(state_dir).resolve()
        self.store = FileStorage(str(self.root / "source-revisions" / self.digest), create=False)

    def history(self) -> list[dict]:
        keys = {k for k in self.store.list_artifacts("revisions/") if k.endswith(".json")}
        records = [
            {"revision": 0, "summary": "Original EPUB", "source_sha256": self.digest, "members": {}}
        ]
        for i in range(1, len(keys) + 1):
            record = self.store.read_artifact(f"revisions/{i}.json")
            if (
                not isinstance(record, dict)
                or record.get("revision") != i
                or record.get("source_sha256") != self.digest
                or not 0 <= record.get("parent", -1) < i
            ):
                raise ArtifactCorrupt("Invalid EPUB revision history")
            records.append(record)
        return records

    def _references(self, revision: int) -> dict[str, str]:
        records = self.history()
        if not 0 <= revision < len(records):
            raise ValueError("Unknown EPUB revision")
        members = {}
        while revision:
            record = records[revision]
            for name, ref in record["members"].items():
                members.setdefault(name, ref)
            revision = record["parent"]
        return members

    def fingerprint(self, revision: int) -> str:
        """Two independent sessions can both have revision 1 of the same input."""
        return digest([self.digest, self._references(revision)])

    def _members(self, revision: int) -> dict[str, bytes]:
        return {
            name: b64decode(load_object(self.store, ref)["content"], validate=True)
            for name, ref in self._references(revision).items()
        }

    def _check(self) -> None:
        if source_sha256(self.source) != self.digest:
            raise ValueError("EPUB changed during editing")

    @contextmanager
    def _edition(self, members: dict[str, bytes]) -> Iterator[str]:
        if not members:
            yield self.source
        else:
            with TemporaryDirectory() as temp:
                yield render_epub(self.source, members, str(Path(temp) / "candidate.epub"))
        self._check()

    def _identity(self, revision: int) -> dict:
        return {"source_sha256": self.digest, "revision": revision}

    def inspect(self, revision: int, resource: str | None = None) -> dict:
        with self._edition(self._members(revision)) as path:
            return inspect_epub(path, resource, content=resource is None)

    def diff(self, start: int, number: int) -> dict:
        with (
            self._edition(self._members(start)) as before,
            self._edition(self._members(number)) as after,
        ):
            return {
                **self._identity(number),
                "from_revision": start,
                **compare_epub(before, after),
            }

    def verify(self, revision: int | None, against: str | None) -> dict:
        number = len(self.history()) - 1 if revision is None else revision
        members = self._members(number)
        candidate = nullcontext(against) if against is not None else self._edition(members)
        with candidate as actual:
            unexpected = unexpected_members(self.source, members, actual)
            result = validate_epub(inspect_epub(self.source), inspect_epub(actual), actual)
            if against is not None:
                self._check()
            return {
                **self._identity(number),
                "verified": not unexpected,
                "unexpected_members": unexpected,
                "remaining_issues": result["remaining_issues"],
                "chapter_count": len(result["chapters"]),
            }

    def _append(
        self,
        expected: int,
        parent: int,
        summary: str,
        changes: dict[str, bytes],
        operations: list[dict],
    ) -> dict:
        with self.store.state_lock():
            self._check()
            if len(self.history()) != expected + 1:
                raise ValueError("EPUB head changed. Inspect the new revision.")
            refs = {
                key: save_object(self.store, {"content": b64encode(value).decode("ascii")})
                for key, value in changes.items()
            }
            record = {
                "source_sha256": self.digest,
                "revision": expected + 1,
                "parent": parent,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "members": refs,
                "operations": operations,
            }
            self.store.write_artifact(f"revisions/{expected + 1}.json", record)
            return record

    def apply(self, plan: SourcePlan, *, dry_run: bool) -> dict:
        if (
            plan.source_sha256 != self.digest
            or plan.base_revision != len(self.history()) - 1
            or plan.base_digest != self.fingerprint(plan.base_revision)
        ):
            raise ValueError("EPUB source or revision mismatch")
        operations = [e.model_dump() for e in plan.operations]
        members = self._members(plan.base_revision)
        with self._edition(members) as original:
            edits_toc = any("op" in edit for edit in operations)
            changed = patch_members(original, operations)
            with self._edition(members | changed) as candidate:
                reports = inspect_epub(original), inspect_epub(candidate)
                validation = validate_epub(*reports, candidate, preview_toc=edits_toc)
                changes = edit_changes(original, candidate, reports, validation)
        result = {
            "dry_run": dry_run,
            "changes": changes,
            "operations": operations,
            **validation,
        }
        if not dry_run:
            result.update(
                self._append(
                    plan.base_revision, plan.base_revision, plan.summary, changed, operations
                )
            )
        return result

    def restore(self, revision: int, expected: int) -> dict:
        self._members(revision)
        return self._append(expected, revision, f"Restore source revision {revision}", {}, [])

    def export(self, revision: int, output: str) -> dict:
        if (
            Path(output).resolve().is_relative_to(self.root)
            or Path(output).suffix.lower() != ".epub"
        ):
            raise ValueError("Choose an .epub destination outside the state directory")
        members = self._members(revision)

        def render(path: str) -> str:
            if members:
                render_epub(self.source, members, path)
                validate_epub(inspect_epub(self.source), inspect_epub(path), path)
            else:
                copyfile(self.source, path)
            self._check()
            return path

        destination = NumberedOutput(output, lambda *_: None)
        path = destination.publish(render, bilingual=False, include_bilingual=False)
        return {"revision": revision, "output": path, "source_sha256": source_sha256(path)}

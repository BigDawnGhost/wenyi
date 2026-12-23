"""Local adapters for isolated workflow state and recoverable book publication."""

from __future__ import annotations

import hashlib
import json
import re
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Iterator

from ..errors import ArtifactCorrupt
from ..files.atomic_write import sync_directory
from ..models.document import Chapter
from ..models.glossary import GlossaryTerm
from .file import FileStorage
from .locks import exclusive_file_lock
from .run_store import WORKSPACE_PENDING

PUBLICATIONS = "workspace-publications/"


def _checksum(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class WorkspaceStorage(FileStorage):
    @contextmanager
    def workflow_lock(self) -> Iterator[None]:
        """Serialize retries independently of the book and export locks inside the pipeline."""
        with exclusive_file_lock(Path(self.run_dir) / ".workspace-run.lock", blocking=False):
            yield

    def workflow_store(self, run: str, *, create: bool = False) -> WorkspaceStorage:
        if not re.fullmatch("[a-f0-9]{64}", run):
            raise ValueError("Invalid workspace run ID")
        root = Path(self.run_dir).resolve()
        path = root / "workspace-runs" / run
        if path.resolve() != path:
            raise ValueError("Workspace run must not use a linked directory")
        return WorkspaceStorage(str(path), create=create)

    def seed_terms(self, terms: list[GlossaryTerm]) -> None:
        """Restore the exact snapshot in a private workflow, including order and metadata."""
        if terms:
            self._replace_terms([asdict(t) for t in terms])

    def workflow_conflicts(self) -> list[dict]:
        return self.open_conflicts() if Path(self.glossary_path).is_file() else []

    def _replace_terms(self, terms: list[dict]) -> None:
        conn = self._g.conn
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            current = {t.source: asdict(t) for t in self._g.all_terms()}
            desired = {t["source"]: t for t in terms}
            if len(desired) != len(terms):
                raise ArtifactCorrupt("Duplicate publication term")
            removed = current.keys() - desired.keys()
            conn.executemany("DELETE FROM glossary WHERE source=?", [(key,) for key in removed])
            changed = [t for t in terms if current.get(t["source"]) != t]
            conn.executemany(
                """INSERT INTO glossary
                (source,target,reading,type,gender,aliases,first_chapter,note,status,updated_at)
                VALUES (:source,:target,:reading,:type,:gender,:aliases,:first_chapter,:note,
                        :status,:updated_at)
                ON CONFLICT(source) DO UPDATE SET target=excluded.target, reading=excluded.reading,
                type=excluded.type, gender=excluded.gender, aliases=excluded.aliases,
                first_chapter=excluded.first_chapter,note=excluded.note,status=excluded.status,
                updated_at=excluded.updated_at""",
                [
                    {**t, "aliases": json.dumps(t["aliases"]), "updated_at": time.time()}
                    for t in changed
                ],
            )
            # Only restoring a deleted entry in the middle requires moving rows.
            rows = [row[0] for row in conn.execute("SELECT source FROM glossary ORDER BY rowid")]
            if rows != list(desired):
                maximum = conn.execute("SELECT max(rowid) FROM glossary").fetchone()[0]
                start = max(0, maximum) + 1
                conn.executemany(
                    "UPDATE glossary SET rowid=? WHERE source=?", enumerate(desired, start)
                )

    def publish(self, record: dict) -> str:
        """Caller owns book and state locks. Commit the redo record before any after-image."""
        publication = _checksum(record)
        self.write_artifact(WORKSPACE_PENDING, {"publication": publication, "record": record})
        sync_directory(self.run_dir)
        self._finish(publication, record)
        return publication

    def recover(self, source_sha256: str) -> dict:
        if not self.exists():
            raise ValueError("No initialized project")
        with self.lock(), self._run.workspace_recovery():
            pending = self.read_artifact(WORKSPACE_PENDING)
            if pending is None:
                if (Path(self.run_dir) / WORKSPACE_PENDING).exists():
                    raise ArtifactCorrupt("Invalid workspace publication journal")
                return {"recovered": False}
            record = pending.get("record") if isinstance(pending, dict) else None
            if not isinstance(record, dict) or _checksum(record) != pending.get("publication"):
                raise ArtifactCorrupt("Invalid workspace publication journal")
            if record.get("source_sha256") != source_sha256:
                raise ValueError("Workspace publication belongs to a different source")
            self._finish(pending["publication"], record)
            return {"recovered": True, "publication": pending["publication"]}

    def publication(self, publication: str) -> dict:
        if not re.fullmatch("[0-9a-f]{64}", publication):
            raise ValueError("Invalid publication ID")
        record = self.read_artifact(f"{PUBLICATIONS}{publication}.json")
        if not isinstance(record, dict) or _checksum(record) != publication:
            raise ArtifactCorrupt("Missing or invalid publication")
        return record

    def _finish(self, publication: str, record: dict) -> None:
        manifest = self.load_manifest()
        if manifest.get("source_sha256") != record["source_sha256"]:
            raise ArtifactCorrupt("Publication source mismatch")
        remaining = {}
        for key, pair in record["images"].items():
            if key == "manifest":
                current = manifest
            elif key == "terms":
                current = [asdict(t) for t in self.all_terms()]
            elif re.fullmatch("chapter:[0-9]+", key):
                current = self.load_chapter(int(key.split(":")[1])).model_dump(mode="json")
            else:
                raise ArtifactCorrupt("Invalid publication image")
            if current == pair["after"]:
                continue
            if current != pair["before"]:
                raise ArtifactCorrupt(f"Publication conflicts with changed {key}")
            remaining[key] = pair["after"]
        for key, value in remaining.items():
            if key.startswith("chapter:"):
                self.save_chapter(Chapter.model_validate(value))
        if any(key.startswith("chapter:") for key in remaining):
            sync_directory(self._run.chapters_dir)
        if "terms" in remaining:
            self._replace_terms(remaining["terms"])
        if "manifest" in remaining:
            self.save_manifest(remaining["manifest"])
        key = f"{PUBLICATIONS}{publication}.json"
        if self.read_artifact(key) is None:
            self.write_artifact(key, record)
        elif self.publication(publication) != record:
            raise ArtifactCorrupt("Inconsistent publication history")
        sync_directory(str(Path(self.run_dir) / PUBLICATIONS))
        sync_directory(self.run_dir)
        self.delete_artifact(WORKSPACE_PENDING)
        sync_directory(self.run_dir)

"""Local adapters for isolated workflow state and recoverable book publication."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Iterator

from ..errors import ArtifactCorrupt
from ..files.atomic_write import sync_directory
from ..models.document import Chapter, Segment
from ..models.glossary import GlossaryTerm
from .file import FileStorage
from .locks import exclusive_file_lock
from .run_store import WORKSPACE_PENDING

PUBLICATIONS = "workspace-publications/"


def _checksum(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _outstanding(key: str, current: object, pair: dict) -> bool:
    """Whether a value is still to be written. Nobody approved replacing a third one."""
    if current == pair["after"]:
        return False
    if current != pair["before"]:
        raise ArtifactCorrupt(f"Publication conflicts with changed {key}")
    return True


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

    def _edited(self, ci: int, pairs: dict[int, dict]) -> Chapter | None:
        """Apply the outstanding images to one chapter; None if all have been written."""
        chapter = self.load_chapter(ci)
        if unknown := pairs.keys() - {segment.index for segment in chapter.segments}:
            raise ArtifactCorrupt(f"Publication names unknown segments of chapter {ci}: {unknown}")
        rows = {
            segment.index: Segment.model_validate(pairs[segment.index]["after"])
            for segment in chapter.segments
            if segment.index in pairs
            and _outstanding(
                f"segment:{ci}:{segment.index}",
                segment.model_dump(mode="json"),
                pairs[segment.index],
            )
        }
        if not rows:
            return None
        return chapter.model_copy(
            update={"segments": [rows.get(segment.index, segment) for segment in chapter.segments]}
        )

    def _finish(self, publication: str, record: dict) -> None:
        manifest = self.load_manifest()
        if manifest.get("source_sha256") != record["source_sha256"]:
            raise ArtifactCorrupt("Publication source mismatch")
        remaining = {}
        segments: dict[int, dict[int, dict]] = defaultdict(dict)
        for key, pair in record["images"].items():
            if match := re.fullmatch("segment:([0-9]+):([0-9]+)", key):
                segments[int(match[1])][int(match[2])] = pair
                continue
            if key == "manifest":
                current = manifest
            elif key == "terms":
                current = [asdict(t) for t in self.all_terms()]
            else:
                raise ArtifactCorrupt("Invalid publication image")
            if _outstanding(key, current, pair):
                remaining[key] = pair["after"]
        # Check every image before the first write.
        edited = [chapter for item in segments.items() if (chapter := self._edited(*item))]
        for chapter in edited:
            self.save_chapter(chapter)
        if edited:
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

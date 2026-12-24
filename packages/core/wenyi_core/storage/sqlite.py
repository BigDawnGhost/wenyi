"""Local SQLite state for the desktop backend, with short transactions.

Resource directories hold only original inputs, parser caches and exports. All mutable
state, including JSON-shaped review artifacts and glossary rows, lives in state.sqlite3.
Long workflow locks are OS locks, never open database transactions.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Literal

from ..errors import ArtifactCorrupt, SchemaTooNew, WenyiError
from ..files.io_path import require_sqlite_path
from ..glossary.store import GlossaryStore, GlossaryTerm
from ..models.document import Chapter, Document
from .artifact_keys import validate_artifact_key
from .chapter_reading import ChapterDigestRow, ChapterNotFound
from .locks import (
    ASSEMBLE_LOCK,
    EXPORT_HISTORY_LOCK,
    RUN_LOCK,
    StorageBusyError,
    exclusive_file_lock,
)
from .protocol import STATUS_DONE, STATUS_PENDING
from .run_store import ExportSnapshotStore, RunStore, source_sha256

#: Schema version this build writes, stored in SQLite's own `user_version`.
#:
#: A database carrying a higher number was created by a newer build, so opening
#: it is refused rather than attempted. The schema is declared with "if not
#: exists" and rows are JSON documents, so an older build sharing a newer file
#: leaves the newer tables untouched while writing rows the newer build reads as
#: complete. Refusing is the only outcome that keeps both versions honest.
#:
#: Older schemas are upgraded on writable opens; recovery opens leave them alone.
#: Version 2 repairs compact counts; version 3 adds lazy paragraph projections.
SCHEMA_VERSION = 3

# An optional index, not a format change. Index only review-bearing events; a
# calendar-day prefix is timezone agnostic once the lookup includes adjacent days.
_REVIEW_EVENTS = """key='events.jsonl' AND json_extract(value, '$.review_id') IS NOT NULL
    AND json_extract(value, '$.event') IN ('review_started', 'review_autofix_finished')"""
_EVENT_DAY = "substr(json_extract(value, '$.ts'), 1, 10)"

# Match the partial expression index exactly; unupgraded databases can run the
# same query without it. The event ledger remains the source of legacy IDs.
_MANUAL_EDIT_EVENTS = (
    "key='events.jsonl' AND json_extract(value, '$.event')='manual_translation_edited'"
)
_GLOSSARY_EVENTS = (
    "key='events.jsonl' AND json_extract(value, '$.event')='batch_glossary_extracted'"
)
_EVENT_CHAPTER = "json_extract(value, '$.chapter')"
_EVENT_SEGMENT = "json_extract(value, '$.index')"

# Re-exported: the class moved to locks.py, but callers still import it from here.
__all__ = ["SCHEMA_VERSION", "CheckedDatabases", "SqliteStorage", "StorageBusyError"]


# SQLite primary result codes. Python 3.10 does not export these constants or
# attach result codes to exceptions, but SQLite can still emit them in reports.
_SQLITE_BUSY, _SQLITE_LOCKED = 5, 6
_SQLITE_CORRUPT, _SQLITE_NOTADB = 11, 26
_CORRUPTION_CODES = (_SQLITE_CORRUPT, _SQLITE_NOTADB)
_LEGACY_SQLITE_ERRORS = {
    "database is locked": _SQLITE_BUSY,
    "database table is locked": _SQLITE_LOCKED,
    "database schema is locked": _SQLITE_LOCKED,
    "database disk image is malformed": _SQLITE_CORRUPT,
    "file is not a database": _SQLITE_NOTADB,
}


def _sqlite_primary_error(error: sqlite3.DatabaseError) -> int | None:
    code = getattr(error, "sqlite_errorcode", None)
    if code is not None:
        return code & 0xFF  # Extended result codes keep the primary code in the low byte.
    message = str(error)
    if message.startswith(("database table is locked:", "database schema is locked:")):
        return _SQLITE_LOCKED
    return _LEGACY_SQLITE_ERRORS.get(message)


class _DatabaseBusy(StorageBusyError):
    """SQLite could not check the database while another connection held a lock."""

    code = "database_busy"
    retryable = True


class CheckedDatabases:
    """Database files whose whole content one process has already checked.

    The check reads every page, so its cost grows with the book. A host that opens
    short-lived stores shares one instance between them to pay it once per file. A
    different file at the same path counts as unchecked, and so does a file SQLite
    has since reported as damaged.
    """

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._files: dict[str, tuple[int, int]] = {}

    @staticmethod
    def _identity(path: str) -> tuple[int, int] | None:
        try:
            info = os.stat(path)
        except OSError:
            return None
        return info.st_dev, info.st_ino

    def covers(self, path: str) -> bool:
        identity = self._identity(path)
        with self._guard:
            return identity is not None and self._files.get(path) == identity

    def add(self, path: str) -> None:
        identity = self._identity(path)
        if identity is not None:
            with self._guard:
                self._files[path] = identity

    def discard(self, path: str) -> None:
        with self._guard:
            self._files.pop(path, None)


class SqliteStorage:
    """One target-isolated local database, safe across threads and processes.

    A reentrant mutex serializes writers; readers use per-thread WAL snapshots.
    Nested state locks use savepoints in the same outer transaction, including
    borrowed glossary operations. Closing all connections drains active snapshots.

    Each connection checks the whole file before using it, unless ``checked`` says
    this process has already done so.
    """

    def __init__(
        self,
        run_dir: str,
        *,
        create: bool = True,
        upgrade: bool | None = None,
        checked: CheckedDatabases | None = None,
    ):
        self.run_dir = os.path.abspath(run_dir)
        self.database_path = os.path.join(self.run_dir, "state.sqlite3")
        self.source_dir = os.path.join(self.run_dir, "source")
        self.reviews_dir = os.path.join(self.run_dir, "reviews")
        self._create = create
        self._upgrade = create if upgrade is None else upgrade
        self._checked = checked
        # The mutex serializes writers across threads; reads use per-thread
        # connections and a WAL snapshot instead of queueing behind it.
        self._mutex = threading.RLock()
        self._lock_local = threading.local()
        self._conn_local = threading.local()
        self._connections: dict[sqlite3.Connection, threading.Thread] = {}
        self._connections_guard = threading.Condition()
        self._readers = 0
        self._closing = False
        # Fail on an unopenable path before any directory is created, so a
        # rejected project leaves nothing behind to clean up.
        require_sqlite_path(self.database_path)
        if create:
            with self._mutex:
                self._connection()

    def _connection(self) -> sqlite3.Connection:
        """Return this thread's lazily opened connection.

        Reads take their own connection so they do not queue behind another
        thread's write transaction; WAL still gives them a consistent snapshot.
        """
        conn = getattr(self._conn_local, "conn", None)
        if conn is not None:
            return conn
        if self._create:
            os.makedirs(self.run_dir, exist_ok=True)
        elif not os.path.isfile(self.database_path):
            raise FileNotFoundError(f"Local state database not found: {self.database_path}")
        # Short-lived model workers write events through this store. Reclaim
        # their connections before opening another one so a long run cannot
        # exhaust file descriptors. Live threads keep their cached connections.
        with self._connections_guard:
            for connection, owner in tuple(self._connections.items()):
                if not owner.is_alive():
                    connection.close()
                    del self._connections[connection]
        # SQLite exposes the new file before its schema transaction commits.
        # Serialize first opens across instances/processes, including discovery;
        # ordinary reads/writes keep using WAL without holding this OS lock.
        with self._file_lock(".schema.lock"), self._reporting_damage():
            conn = self._open_connection()
        # Readers must not take the writer mutex: close_all holds it while
        # draining snapshots, and a first read may still be opening its connection.
        with self._connections_guard:
            self._connections[conn] = threading.current_thread()
        self._conn_local.conn = conn
        self._conn_local.depth = 0
        return conn

    def _database_present(self) -> bool:
        """Report whether this store already has a database to read from."""
        if getattr(self._conn_local, "conn", None) is not None:
            return True
        return os.path.isfile(self.database_path)

    def _open_connection(self) -> sqlite3.Connection:
        """Called under the short schema initialization lock."""
        from .sqlite_reader_index import install

        # SQLite rejects the extended-length prefix, so a long database path
        # cannot be rescued the way an ordinary file path can. Checking first
        # replaces "unable to open database file" with a message naming the limit.
        uri = Path(require_sqlite_path(self.database_path)).as_uri() + (
            "?mode=rwc" if self._create else "?mode=rw"
        )
        conn = sqlite3.connect(uri, uri=True, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            self._check_database_integrity(conn)
            conn.execute("PRAGMA foreign_keys = ON")
            if conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                conn.execute("PRAGMA journal_mode = WAL")
            # synchronous is connection-local. Set it before writing so SQLite syncs
            # the WAL at transaction commit, including commits containing checkpoints.
            conn.execute("PRAGMA synchronous = FULL")
            version = self._check_schema_version(conn)
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='artifacts'"
            ).fetchone():
                if not self._create:
                    raise ValueError(f"Invalid local state database: {self.database_path}")
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS artifacts "
                    "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                )
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS artifact_records "
                    "(sequence INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "key TEXT NOT NULL REFERENCES artifacts(key) ON DELETE CASCADE, "
                    "value TEXT NOT NULL)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS artifact_records_key "
                    "ON artifact_records(key, sequence)"
                )
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS chapter_statistics "
                    "(chapter_index INTEGER PRIMARY KEY, "
                    "artifact_key TEXT NOT NULL REFERENCES artifacts(key) ON DELETE CASCADE, "
                    "title TEXT NOT NULL, meta TEXT NOT NULL, "
                    "word_count INTEGER NOT NULL, target_word_count INTEGER NOT NULL)"
                )
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS segment_revisions "
                    "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "artifact_key TEXT NOT NULL REFERENCES artifacts(key) ON DELETE CASCADE, "
                    "chapter_index INTEGER NOT NULL, segment_index INTEGER NOT NULL, "
                    "kind TEXT NOT NULL, previous_target TEXT, new_target TEXT, "
                    "created_at TEXT NOT NULL)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS segment_revisions_segment "
                    "ON segment_revisions(chapter_index, segment_index, id)"
                )
                GlossaryStore.initialize_schema(conn)
                install(conn)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                conn.commit()
            elif self._upgrade and version < SCHEMA_VERSION:
                # Only derived summaries change. Publish their new counting rule
                # and the version together, or leave the old database untouched.
                conn.execute("BEGIN IMMEDIATE")
                if version < 2:
                    conn.execute("DELETE FROM chapter_statistics")
                    for row in conn.execute(
                        "SELECT key, value FROM artifacts "
                        "WHERE key >= 'chapters/' AND key < 'chapters0'"
                    ):
                        if re.fullmatch(r"chapters/ch\d+\.json", row["key"]):
                            chapter = Chapter.model_validate(json.loads(row["value"]))
                            if row["key"] != f"chapters/ch{chapter.index}.json":
                                raise ValueError("Chapter index does not match its artifact key")
                            self._save_chapter_statistics(conn, chapter)
                install(conn)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                conn.commit()
            if self._upgrade:
                conn.execute(
                    f"CREATE INDEX IF NOT EXISTS review_events_by_day "
                    f"ON artifact_records(key, {_EVENT_DAY}) WHERE {_REVIEW_EVENTS}"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS manual_translation_events_segment "
                    f"ON artifact_records({_EVENT_CHAPTER}, {_EVENT_SEGMENT}) "
                    f"WHERE {_MANUAL_EDIT_EVENTS}"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS glossary_events_by_chapter "
                    f"ON artifact_records({_EVENT_CHAPTER}) WHERE {_GLOSSARY_EVENTS}"
                )
        except BaseException:
            conn.close()
            raise
        return conn

    def _check_database_integrity(self, conn: sqlite3.Connection) -> None:
        """Check a new connection without mistaking an unreadable database for damage."""
        checked = self._checked is not None and self._checked.covers(self.database_path)
        try:
            if checked:
                # Reading the header and schema still tells a locked or unreadable file apart.
                conn.execute("SELECT 1 FROM sqlite_master").fetchone()
                return
            row = conn.execute("PRAGMA quick_check").fetchone()
        except sqlite3.DatabaseError as error:
            code = _sqlite_primary_error(error)
            if code in (_SQLITE_BUSY, _SQLITE_LOCKED):
                raise _DatabaseBusy(
                    f"Local state database is busy: {self.database_path}. "
                    "Wait for the other operation to finish, then retry."
                ) from error
            # _connection explains damage; I/O, permission and other failures stay as they are.
            raise

        report = row[0] if row is not None else "SQLite returned no integrity-check result"
        if report == "ok":
            if self._checked is not None:
                self._checked.add(self.database_path)
            return
        # SQLite's B-tree check can also include page read failures in a result
        # row. An unreadable page is not proof of damage without a corruption code.
        page_errors = re.findall(r"unable to get the page\. error code=(\d+)$", report, re.M)
        if (
            row is None
            or re.search(r"(?:failed to get page \d+|Failed to read ptrmap key=\d+)$", report, re.M)
            or any((int(code) & 0xFF) not in _CORRUPTION_CODES for code in page_errors)
        ):
            raise WenyiError(
                f"Could not check the local state database ({report}): {self.database_path}. "
                "Check that the project drive is available and retry.",
                code="database_integrity_check_failed",
            )
        raise self._database_corrupt(report)

    @contextmanager
    def _reporting_damage(self) -> Iterator[None]:
        """Explain damage SQLite finds while the database is in use, and check it again."""
        try:
            yield
        except sqlite3.DatabaseError as error:
            if _sqlite_primary_error(error) not in _CORRUPTION_CODES:
                raise
            if self._checked is not None:
                self._checked.discard(self.database_path)
            raise self._database_corrupt(str(error)) from error

    def _database_corrupt(self, report: str) -> WenyiError:
        return WenyiError(
            f"Local state database is corrupted ({report}): {self.database_path}. "
            "Close Wenyi and preserve a copy of the entire project directory, "
            "including any SQLite sidecar files. Restore from a known-good project backup "
            "if available.",
            code="database_corrupt",
        )

    def _check_schema_version(self, conn: sqlite3.Connection) -> int:
        """Refuse newer schemas before reading data or attempting an upgrade.

        Writable opens repair older compact counts and stamp the schema after
        table creation. Recovery/read-only opens neither migrate nor stamp it.
        """
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if not isinstance(version, int) or isinstance(version, bool) or version < 0:
            raise ValueError(f"Invalid local state database: {self.database_path}")
        if version > SCHEMA_VERSION:
            raise SchemaTooNew(
                "This project was created by a newer version of Wenyi "
                f"(database schema {version}, this version supports {SCHEMA_VERSION}). "
                "Update Wenyi to open it: an older version would read the project "
                "incompletely.",
                code="database_schema_too_new",
            )
        return version

    def close(self) -> None:
        """Release this thread's connection; other threads release their own.

        Callers borrow a storage for one operation and close it in a finally
        block, so closing every thread's connection would break a concurrent
        caller still holding its own.
        """
        self._check_close()
        with self._mutex:
            conn = getattr(self._conn_local, "conn", None)
            self._conn_local.conn = None
            self._conn_local.depth = 0
            if conn is not None:
                with self._connections_guard:
                    self._connections.pop(conn, None)
                conn.close()

    def _check_close(self) -> None:
        if getattr(self._conn_local, "depth", 0) or getattr(self._conn_local, "read_depth", 0):
            raise RuntimeError("Cannot close storage inside a state transaction or read snapshot")

    def close_all(self) -> None:
        """Drain operations and invalidate every thread's cached connection."""
        self._check_close()
        with self._mutex:
            with self._connections_guard:
                self._closing = True
                try:
                    self._connections_guard.wait_for(lambda: self._readers == 0)
                    connections, self._connections = self._connections, {}
                    # Replacing the TLS object invalidates caches in surviving worker
                    # threads too, not only in the thread releasing the run lock.
                    self._conn_local = threading.local()
                    for conn in connections:
                        conn.close()
                finally:
                    self._closing = False
                    self._connections_guard.notify_all()

    @contextmanager
    def state_lock(self) -> Iterator[None]:
        """Commit a short atomic state change; nested failures roll back their savepoint."""
        with self._mutex, self._reporting_damage():
            conn = self._connection()
            depth = self._conn_local.depth
            savepoint = f"state_{depth}"
            conn.execute("BEGIN IMMEDIATE" if depth == 0 else f"SAVEPOINT {savepoint}")
            self._conn_local.depth += 1
            try:
                yield
            except BaseException:
                if depth == 0:
                    conn.rollback()
                else:
                    conn.execute(f"ROLLBACK TO {savepoint}")
                    conn.execute(f"RELEASE {savepoint}")
                raise
            else:
                try:
                    if depth == 0:
                        conn.commit()
                    else:
                        conn.execute(f"RELEASE {savepoint}")
                except BaseException:
                    if depth == 0:
                        conn.rollback()
                    raise
            finally:
                self._conn_local.depth -= 1

    @contextmanager
    def _read_lock(self) -> Iterator[None]:
        """Take a WAL snapshot on this thread's own connection.

        Register the outer snapshot before opening its connection. Shutdown waits
        for existing readers, including nested reads, without admitting new ones.
        """
        with self._connections_guard:
            depth = getattr(self._conn_local, "read_depth", 0)
            if not depth:
                self._connections_guard.wait_for(lambda: not self._closing)
                self._readers += 1
            self._conn_local.read_depth = depth + 1
        try:
            with self._reporting_damage():
                conn = self._connection()
                if conn.in_transaction:
                    yield
                    return
                conn.execute("BEGIN")
                try:
                    yield
                finally:
                    conn.rollback()
        finally:
            with self._connections_guard:
                self._conn_local.read_depth = depth
                if not depth:
                    self._readers -= 1
                    self._connections_guard.notify_all()

    @contextmanager
    def _file_lock(self, filename: str, *, blocking: bool = True) -> Iterator[None]:
        """Reenter only for this instance's owning thread, never another caller."""
        depths = getattr(self._lock_local, "depths", None)
        if depths is None:
            depths = self._lock_local.depths = {}
        if depths.get(filename, 0):
            depths[filename] += 1
            try:
                yield
            finally:
                depths[filename] -= 1
            return
        with self._process_file_lock(filename, blocking=blocking):
            depths[filename] = 1
            try:
                yield
            finally:
                depths.pop(filename, None)

    @contextmanager
    def _process_file_lock(self, filename: str, *, blocking: bool) -> Iterator[None]:
        """Delegate to the shared primitive so every store locks the same way."""
        if self._create:
            os.makedirs(self.run_dir, exist_ok=True)
        with exclusive_file_lock(os.path.join(self.run_dir, filename), blocking=blocking):
            yield

    @contextmanager
    def lock(self, blocking: bool = True) -> Iterator[None]:
        with self._file_lock(RUN_LOCK, blocking=blocking):
            try:
                yield
            finally:
                if self._lock_local.depths[RUN_LOCK] == 1:
                    # The run lock owns the whole store: every thread's
                    # connection is released when it finally exits.
                    self.close_all()

    def assemble_lock(self):
        return self._file_lock(ASSEMBLE_LOCK)

    @contextmanager
    def export_history_lock(self, blocking: bool = True) -> Iterator[None]:
        """Serialize publication, download opening and retention, not rendering."""
        with self._file_lock(EXPORT_HISTORY_LOCK, blocking=blocking):
            yield

    def export_lock(self, export_id: int, blocking: bool = True):
        if not isinstance(export_id, int) or isinstance(export_id, bool) or export_id <= 0:
            raise ValueError("Invalid export identifier")
        digest = hashlib.sha256(str(export_id).encode("ascii")).hexdigest()
        return self._file_lock(f".export-{digest}.lock", blocking=blocking)

    _key = staticmethod(validate_artifact_key)

    def read_artifact(self, key: str) -> Any | None:
        key = self._key(key)
        if not self._database_present():
            return None
        with self._read_lock():
            row = (
                self._connection()
                .execute("SELECT value FROM artifacts WHERE key=?", (key,))
                .fetchone()
            )
        if row is None:
            return None
        try:
            return json.loads(row[0])
        except json.JSONDecodeError as error:
            raise ArtifactCorrupt(f"Artifact {key} is corrupt at byte {error.pos}") from error

    def write_artifact(self, key: str, value: Any) -> None:
        key = self._key(key)
        encoded = json.dumps(value, ensure_ascii=False)
        with self.state_lock():
            conn = self._connection()
            conn.execute("DELETE FROM artifact_records WHERE key=?", (key,))
            conn.execute(
                "INSERT INTO artifacts(key,value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, encoded),
            )
            if conn.execute("PRAGMA user_version").fetchone()[0] >= 3:
                from .sqlite_reader_index import refresh

                refresh(conn, key, value)
            # Generic artifact writes must not leave a summary for an old body.
            # save_chapter replaces it in this same transaction; raw writes use
            # the read-only fallback until the next normal chapter save.
            if key.startswith("chapters/"):
                conn.execute("DELETE FROM chapter_statistics WHERE artifact_key=?", (key,))

    def delete_artifact(self, key: str) -> None:
        key = self._key(key)
        with self.state_lock():
            self._connection().execute("DELETE FROM artifacts WHERE key=?", (key,))

    def list_artifacts(self, prefix: str = "") -> list[str]:
        prefix = self._key(prefix, prefix=True)
        if not self._database_present():
            return []
        with self._read_lock():
            # A binary range uses the primary-key index, including literal '%' and '_'.
            rows = self._connection().execute(
                "SELECT key FROM artifacts WHERE key>=? AND key<? ORDER BY key",
                (prefix, prefix + chr(0x10FFFF)),
            )
            return [row[0] for row in rows]

    def append_artifact_record(self, key: str, record: dict) -> None:
        """Append atomically, joining the surrounding state transaction if present.

        WAL sync is handled by SQLite at the outer commit, not per record.
        """
        key = self._key(key)
        with self.state_lock():
            conn = self._connection()
            conn.execute(
                "INSERT INTO artifacts(key,value) VALUES (?, 'null') ON CONFLICT(key) DO NOTHING",
                (key,),
            )
            conn.execute(
                "INSERT INTO artifact_records(key,value) VALUES (?,?)",
                (key, json.dumps(record, ensure_ascii=False)),
            )

    def read_artifact_records(self, key: str) -> list[dict]:
        key = self._key(key)
        if not self._database_present():
            return []
        with self._read_lock():
            return [
                json.loads(row[0])
                for row in self._connection().execute(
                    "SELECT value FROM artifact_records WHERE key=? ORDER BY sequence", (key,)
                )
            ]

    def exists(self) -> bool:
        return isinstance(self.read_artifact("manifest.json"), dict)

    def begin_initialization(self, source_hash: str) -> None:
        if not re.fullmatch(r"[0-9a-f]{64}", source_hash):
            raise ValueError("Invalid source SHA-256 format")
        with self.state_lock():
            if self.exists():
                raise ValueError("Translation state is already initialized")
            previous = self.read_artifact("initializing.json") or {}
            same_source = previous.get("source_sha256") == source_hash
            if same_source:
                self.recover_usage()
            parsed = self.read_artifact("parsed_document.json")
            keep_source = isinstance(parsed, dict) and parsed.get("source_sha256") == source_hash
            for key in self.list_artifacts():
                if keep_source and key in {"parsed_document.json", "preview.json"}:
                    continue
                if same_source and (
                    key in {"events.jsonl", "usage.json"}
                    or key.startswith(("reviews/", "preparation/"))
                ):
                    continue
                self.delete_artifact(key)
            conn = self._connection()
            conn.execute("DELETE FROM glossary")
            conn.execute("DELETE FROM term_conflicts")
            self.write_artifact("initializing.json", {"source_sha256": source_hash})

    def finish_initialization(self) -> None:
        self.delete_artifact("initializing.json")

    def stage_document(self, doc: Document, *, source_hash: str | None = None) -> dict:
        digest = source_hash or source_sha256(doc.source_path)
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid source SHA-256 format")
        metadata = dict(doc.meta)
        annotations = metadata.pop("epub_annotation_contexts", None)
        with self.state_lock():
            if annotations:
                self.save_annotation_contexts(annotations)
            else:
                self.delete_artifact("annotation_contexts.json")
            self.save_chapters(doc.chapters)
        return {
            "title": doc.title,
            "fmt": doc.fmt,
            "source_sha256": digest,
            "source_lang": doc.source_lang,
            "target_lang": doc.target_lang,
            "meta": metadata,
            "chapters": [
                {
                    "index": chapter.index,
                    "title": chapter.title,
                    "href": chapter.href,
                    "toc_entry_id": chapter.meta.get("toc_entry_id"),
                    "status": STATUS_PENDING,
                }
                for chapter in doc.chapters
            ],
        }

    def init_from_document(self, doc: Document) -> dict:
        with self.state_lock():
            manifest = self.stage_document(doc)
            manifest["initialized"] = True
            self.save_manifest(manifest)
            self.finish_initialization()
        return manifest

    def ensure_source_identity(self, input_path: str, *, actual_sha256: str | None = None) -> str:
        actual = actual_sha256 or source_sha256(input_path)
        RunStore._validate_source_identity(self.load_manifest(), actual)
        return actual

    def create_export_snapshot(self, *, actual_sha256: str) -> ExportSnapshotStore:
        with self._read_lock():
            manifest = self.load_manifest()
            RunStore._validate_source_identity(manifest, actual_sha256)
            entries = manifest.get("chapters")
            if not isinstance(entries, list):
                raise ValueError("Invalid chapter inventory in translation state")
            chapters = {}
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError("Invalid chapter entry in translation state")
                index = entry.get("index")
                if not isinstance(index, int) or isinstance(index, bool):
                    raise ValueError("Invalid chapter index in translation state")
                if index in chapters:
                    raise ValueError(f"Duplicate chapter index in translation state: {index}")
                # Reuse this manifest: per-chapter reloads make large exports quadratic.
                chapter = self._load_chapter(index, entry)
                if chapter.index != index:
                    raise ValueError(f"Chapter index mismatch: {index}")
                chapters[index] = chapter
        return ExportSnapshotStore(self.run_dir, manifest, chapters)

    def save_manifest(self, manifest: dict) -> None:
        self.write_artifact("manifest.json", manifest)

    def load_manifest(self) -> dict:
        manifest = self.read_artifact("manifest.json")
        if manifest is None:
            raise FileNotFoundError(f"Translation state is not initialized: {self.database_path}")
        return manifest

    def set_chapter_status(self, ci: int, status: str) -> None:
        with self.state_lock():
            manifest = self.load_manifest()
            for chapter in manifest["chapters"]:
                if chapter["index"] == ci:
                    chapter["status"] = status
                    break
            self.save_manifest(manifest)

    def pending_chapters(self) -> list[int]:
        return [
            chapter["index"]
            for chapter in self.load_manifest()["chapters"]
            if chapter["status"] != STATUS_DONE
        ]

    _CHAPTER_BATCH_SIZE = 500

    def save_chapter(
        self, chapter: Chapter, *, revision_kind: Literal["manual"] | None = None
    ) -> None:
        if revision_kind not in (None, "manual"):
            raise ValueError("Invalid chapter revision kind")
        self.save_chapters([chapter], revision_kind=revision_kind)

    def save_chapters(
        self,
        chapters: Iterable[Chapter],
        *,
        revision_kind: Literal["manual"] | None = None,
    ) -> None:
        """Upsert many chapters in one transaction with chunked statements.

        Staging hundreds of chapters one by one commits one transaction per
        chapter; batching keeps a single transaction and about one statement
        round trip per _CHAPTER_BATCH_SIZE chunk. Chapter upserts and
        segment rewrites are idempotent, and revision records only log actual
        segment changes, so retrying or resuming a batch never double-counts
        history.
        """
        if revision_kind not in (None, "manual"):
            raise ValueError("Invalid chapter revision kind")
        chapter_list = list(chapters)
        if not chapter_list:
            return
        with self.state_lock():
            conn = self._connection()
            index_version = conn.execute("PRAGMA user_version").fetchone()[0]
            for start in range(0, len(chapter_list), self._CHAPTER_BATCH_SIZE):
                chunk = chapter_list[start : start + self._CHAPTER_BATCH_SIZE]
                entries = [
                    (self._key(f"chapters/ch{chapter.index}.json"), chapter, chapter.model_dump())
                    for chapter in chunk
                ]
                previous = self._read_artifact_bodies(conn, [entry[0] for entry in entries])
                conn.executemany(
                    "DELETE FROM artifact_records WHERE key=?",
                    [(entry[0],) for entry in entries],
                )
                conn.executemany(
                    "INSERT INTO artifacts(key,value) VALUES (?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    [(key, json.dumps(payload, ensure_ascii=False)) for key, _, payload in entries],
                )
                if index_version >= 3:
                    from .sqlite_reader_index import refresh

                    for key, _, payload in entries:
                        refresh(conn, key, payload)
                conn.executemany(
                    "DELETE FROM chapter_statistics WHERE artifact_key=?",
                    [(entry[0],) for entry in entries],
                )
                for key, chapter, payload in entries:
                    self._record_chapter_changes(chapter, previous.get(key), kind=revision_kind)
                    previous[key] = payload
                conn.executemany(
                    "INSERT INTO chapter_statistics "
                    "(chapter_index, artifact_key, title, meta, word_count, target_word_count) "
                    "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(chapter_index) DO UPDATE SET "
                    "artifact_key=excluded.artifact_key, title=excluded.title, meta=excluded.meta, "
                    "word_count=excluded.word_count, target_word_count=excluded.target_word_count",
                    [self._chapter_statistics_row(chapter) for _, chapter, _ in entries],
                )

    def _read_artifact_bodies(self, conn: sqlite3.Connection, keys: list[str]) -> dict[str, dict]:
        """Read the committed bodies stored under the given keys in one query."""
        if not keys or not self._database_present():
            return {}
        placeholders = ",".join("?" * len(keys))
        rows = conn.execute(
            f"SELECT key, value FROM artifacts WHERE key IN ({placeholders})", keys
        ).fetchall()
        bodies: dict[str, dict] = {}
        for key, value in rows:
            try:
                bodies[key] = json.loads(value)
            except json.JSONDecodeError as error:
                raise ArtifactCorrupt(f"Artifact {key} is corrupt at byte {error.pos}") from error
        return bodies

    @staticmethod
    def _chapter_statistics_row(chapter: Chapter) -> tuple:
        segments = chapter.text_segments
        return (
            chapter.index,
            f"chapters/ch{chapter.index}.json",
            chapter.title,
            json.dumps(chapter.meta, ensure_ascii=False),
            len(segments),
            sum(segment.target is not None for segment in segments),
        )

    @staticmethod
    def _save_chapter_statistics(conn: sqlite3.Connection, chapter: Chapter) -> None:
        conn.execute(
            "INSERT INTO chapter_statistics "
            "(chapter_index, artifact_key, title, meta, word_count, target_word_count) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(chapter_index) DO UPDATE SET "
            "artifact_key=excluded.artifact_key, title=excluded.title, meta=excluded.meta, "
            "word_count=excluded.word_count, target_word_count=excluded.target_word_count",
            SqliteStorage._chapter_statistics_row(chapter),
        )

    @contextmanager
    def _chapter_statistics_snapshot(self) -> Iterator[tuple[list[dict], dict[int, sqlite3.Row]]]:
        """Read the inventory and its compact rows in the same WAL snapshot."""
        if not self._database_present():
            yield [], {}
            return
        with self._read_lock():
            manifest = self.read_artifact("manifest.json") or {}
            conn = self._connection()
            # Old writers used different counts. Never trust those rows, or
            # change the database during read-only recovery inspection.
            rows = (
                {
                    row["chapter_index"]: row
                    for row in conn.execute("SELECT * FROM chapter_statistics")
                }
                if conn.execute("PRAGMA user_version").fetchone()[0] >= 2
                else {}
            )
            yield manifest.get("chapters", []), rows

    def read_chapter_digests(self) -> list[ChapterDigestRow]:
        """Read saved titles and digests in manifest order without counting paragraphs."""
        digests = []
        with self._chapter_statistics_snapshot() as (entries, rows):
            for entry in entries:
                ci = entry["index"]
                row = rows.get(ci)
                if row is not None:
                    digests.append((ci, row["title"], json.loads(row["meta"]).get("source_digest")))
                    continue
                # Legacy state and generic artifact writes can lack a compact row.
                try:
                    chapter = self._load_chapter(ci, entry)
                except FileNotFoundError:
                    raise ChapterNotFound(ci) from None
                digests.append((chapter.index, chapter.title, chapter.meta.get("source_digest")))
        return digests

    def chapter_statistics(self) -> list[dict]:
        """Read summaries in manifest order, including headings and empty targets."""
        with self.read_chapter_statistics_snapshot() as chapters:
            return list(chapters)

    @contextmanager
    def read_chapter_statistics_snapshot(self) -> Iterator[Iterator[dict]]:
        """Keep manifest, compact counts and the caller's review reads in one snapshot."""
        with self._chapter_statistics_snapshot() as (entries, rows):

            def summaries():
                for entry in entries:
                    ci = entry["index"]
                    row = rows.get(ci)
                    if row is None:
                        chapter = self._load_chapter(ci, entry)
                        segments = chapter.text_segments
                        title, meta = chapter.title, chapter.meta
                        count = len(segments)
                        translated = sum(segment.target is not None for segment in segments)
                    else:
                        title, meta = row["title"], json.loads(row["meta"])
                        count, translated = row["word_count"], row["target_word_count"]
                    yield {
                        "index": ci,
                        "title": title,
                        "title_translated": self._translated_title(entry, meta),
                        "status": entry.get("status") or STATUS_PENDING,
                        "word_count": count,
                        "target_word_count": translated,
                        "meta": meta,
                    }

            chapters = summaries()
            try:
                yield chapters
            finally:
                chapters.close()

    def _record_chapter_changes(
        self, chapter: Chapter, previous: dict | None, *, kind: Literal["manual"] | None
    ) -> None:
        old = {
            segment["index"]: (segment.get("target"), segment.get("target_before_polish"))
            for segment in (previous or {}).get("segments", [])
        }
        changes = []
        timestamp = datetime.now().astimezone().isoformat()
        for segment in chapter.segments:
            before, old_polish = old.get(segment.index, (None, None))
            after, unpolished = segment.target, segment.target_before_polish
            if before == after:
                continue
            base = (f"chapters/ch{chapter.index}.json", chapter.index, segment.index)
            if (
                kind is None
                and unpolished is not None
                and unpolished != old_polish
                and unpolished != after
            ):
                if before != unpolished:
                    changes.append(
                        (
                            *base,
                            "translation" if before is None else "update",
                            before,
                            unpolished,
                            timestamp,
                        )
                    )
                changes.append((*base, "polish", unpolished, after, timestamp))
            else:
                changes.append(
                    (
                        *base,
                        kind or ("translation" if before is None else "update"),
                        before,
                        after,
                        timestamp,
                    )
                )
        self._connection().executemany(
            "INSERT INTO segment_revisions "
            "(artifact_key, chapter_index, segment_index, kind, previous_target, "
            "new_target, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            changes,
        )

    def load_segment_history(self, ci: int, si: int) -> list[dict]:
        """Return newest-first revisions, preserving NULL and empty target distinctions."""
        with self._read_lock():
            try:
                chapter = self.load_chapter(ci)
            except FileNotFoundError as error:
                raise KeyError("segment not found") from error
            segment = next((segment for segment in chapter.segments if segment.index == si), None)
            if segment is None:
                raise KeyError("segment not found")
            rows = (
                self._connection()
                .execute(
                    "SELECT * FROM segment_revisions WHERE chapter_index=? AND segment_index=? "
                    "ORDER BY created_at DESC, id DESC",
                    (ci, si),
                )
                .fetchall()
            )
            ordered = [
                (
                    row["created_at"],
                    row["id"],
                    {
                        "id": f"revision-{row['id']}",
                        "kind": row["kind"],
                        "before": row["previous_target"],
                        "after": row["new_target"],
                        "created_at": row["created_at"],
                    },
                )
                for row in rows
            ]
            # Event-only manual edits remain visible without duplicating recorded revisions.
            for row in self._connection().execute(
                f"SELECT sequence,value FROM artifact_records WHERE {_MANUAL_EDIT_EVENTS} "
                f"AND {_EVENT_CHAPTER}=? AND {_EVENT_SEGMENT}=? ORDER BY sequence",
                (ci, si),
            ):
                event = json.loads(row["value"])
                if (
                    not event.get("history_recorded")
                    and "before" in event
                    and "after" in event
                    and event["before"] != event["after"]
                ):
                    date = event.get("ts", "")
                    ordered.append(
                        (
                            date,
                            row["sequence"],
                            {
                                "id": f"event-{row['sequence']}",
                                "kind": "manual",
                                "before": event["before"],
                                "after": event["after"],
                                "created_at": date,
                            },
                        )
                    )
            history = [
                entry for _, _, entry in sorted(ordered, key=lambda row: row[:2], reverse=True)
            ]
            target, unpolished = segment.target, segment.target_before_polish
            if target is not None and (not history or history[0]["after"] != target):
                history.insert(
                    0,
                    {
                        "id": "current-snapshot",
                        "kind": "snapshot",
                        "before": None,
                        "after": target,
                        "created_at": None,
                    },
                )
            if unpolished is not None and not any(
                unpolished in (entry["before"], entry["after"]) for entry in history
            ):
                history.append(
                    {
                        "id": "before-polish",
                        "kind": "before_polish",
                        "before": None,
                        "after": unpolished,
                        "created_at": None,
                    }
                )
            return history

    def save_chapter_with_status(self, chapter: Chapter, status: str) -> None:
        with self.state_lock():
            self.save_chapter(chapter)
            self.set_chapter_status(chapter.index, status)

    @staticmethod
    def _translated_title(entry: dict, meta: dict) -> str | None:
        # Presence matters: explicit clearing must not revive an older chapter title.
        if "title_translated" in entry:
            return entry["title_translated"] or None
        return meta.get("title_translated") or None

    def load_chapter(self, ci: int) -> Chapter:
        if not self._database_present():
            raise FileNotFoundError(f"Chapter not found: {ci}")
        with self._read_lock():
            manifest = self.read_artifact("manifest.json") or {}
            entry = next(
                (entry for entry in manifest.get("chapters", []) if entry["index"] == ci), {}
            )
            return self._load_chapter(ci, entry)

    def _prepare_reader(self, ci: int, parsed: dict | None = None) -> bool:
        from .sqlite_reader_index import prepare

        with self._read_lock():
            conn = self._connection()
            if conn.execute("PRAGMA user_version").fetchone()[0] < 3:
                return False
            key = "parsed_document.json" if parsed is not None else f"chapters/ch{ci}.json"
            if conn.execute(
                "SELECT 1 FROM reader_chapters WHERE artifact_key=? AND chapter_index=?", (key, ci)
            ).fetchone():
                return True
        # Do not escalate a recovery snapshot into a writer. Normal Desktop reads
        # explicitly permit upgrades and lazy projection construction.
        if not self._upgrade:
            return False
        with self.state_lock():
            prepare(self._connection(), ci, parsed)
        return True

    def read_chapter_window(
        self,
        ci: int,
        *,
        offset: int,
        limit: int,
        around: int | None = None,
        parsed: dict | None = None,
    ) -> dict:
        from .sqlite_reader_index import IndexedChapterReader
        from .sqlite_reading import SqliteChapterReader

        indexed = self._prepare_reader(ci, parsed)
        with self._read_lock():
            reader = IndexedChapterReader if indexed else SqliteChapterReader
            result = reader(self._connection(), ci, parsed).window(offset, limit, around)
            if parsed is None:
                manifest = self.read_artifact("manifest.json") or {}
                entry = next(
                    (entry for entry in manifest.get("chapters", []) if entry["index"] == ci),
                    {},
                )
                result["title_translated"] = self._translated_title(
                    entry, {"title_translated": result["title_translated"]}
                )
            return result

    def read_chapter_targets(self, ci: int, indices: list[int]) -> list[dict]:
        from .sqlite_reader_index import IndexedChapterReader
        from .sqlite_reading import SqliteChapterReader

        indexed = self._prepare_reader(ci)
        with self._read_lock():
            reader = IndexedChapterReader if indexed else SqliteChapterReader
            try:
                return reader(self._connection(), ci, None).targets(indices)
            except KeyError:
                return []

    @contextmanager
    def read_chapters_snapshot(self) -> Iterator[Iterator[tuple[dict, Chapter]]]:
        """Yield manifest entries and chapter bodies lazily from one read snapshot.

        Parse the manifest once, preserving its chapter order and translated titles.
        Close the iterator before releasing the snapshot, including on early exits,
        so it cannot read chapters outside this context.
        """
        with self._read_lock():
            manifest = self.load_manifest()
            chapters = (
                (entry, self._load_chapter(entry["index"], entry))
                for entry in manifest.get("chapters", [])
            )
            try:
                yield chapters
            finally:
                chapters.close()

    def _load_chapter(self, ci: int, entry: dict) -> Chapter:
        """Load one chapter body, applying its already-read manifest entry's title."""
        value = self.read_artifact(f"chapters/ch{ci}.json")
        if value is None:
            raise FileNotFoundError(f"Chapter not found: {ci}")
        chapter = Chapter.model_validate(value)
        translated = self._translated_title(entry, chapter.meta)
        if translated is not None:
            chapter.meta["title_translated"] = translated
        elif "title_translated" in entry:
            chapter.meta.pop("title_translated", None)
        return chapter

    def save_annotation_contexts(self, data: dict) -> None:
        self.write_artifact("annotation_contexts.json", data)

    def load_annotation_contexts(self) -> dict | None:
        return self.read_artifact("annotation_contexts.json")

    def save_analysis(self, data: dict) -> None:
        self.write_artifact("analysis.json", data)

    def load_analysis(self) -> dict | None:
        return self.read_artifact("analysis.json")

    def save_usage(self, data: dict) -> None:
        self.write_artifact("usage.json", data)

    def load_usage(self) -> dict | None:
        return self.read_artifact("usage.json")

    @classmethod
    def _usage_key(cls, relative: str) -> str:
        key = cls._key(relative)
        if key != "usage.json" and not re.fullmatch(r"reviews/review-[^/]+/usage\.json", key):
            raise ValueError("Invalid usage journal destination")
        return key

    def prepare_usage_commit(self, ledgers: dict[str, dict]) -> None:
        from ..llm.routing import identity

        with self.state_lock():
            entries = [
                {
                    "path": self._usage_key(key),
                    "before": identity(self.read_artifact(key)),
                    "value": value,
                }
                for key, value in ledgers.items()
            ]
            self.write_artifact("usage-pending.json", {"version": 1, "entries": entries})

    def recover_usage(self) -> None:
        from ..llm.routing import identity
        from ..llm.usage import validate_usage

        with self.state_lock():
            pending = self.read_artifact("usage-pending.json")
            if pending is None:
                return
            if pending.get("version") != 1 or not isinstance(pending.get("entries"), list):
                raise ValueError("Invalid usage journal")
            for entry in pending["entries"]:
                key = self._usage_key(entry["path"])
                value = validate_usage(entry["value"])
                if identity(self.read_artifact(key)) not in {entry["before"], identity(value)}:
                    raise ValueError("Usage ledger changed outside its pending commit")
                self.write_artifact(key, value)
            self.delete_artifact("usage-pending.json")

    def record_timing(self, record: dict[str, Any]) -> dict[str, Any]:
        with self.state_lock():
            ledger = self.load_timing() or {"runs": []}
            runs = {run["id"]: run for run in ledger["runs"]}
            runs[record["id"]] = record
            ledger = {
                "total_seconds": sum(run["elapsed_seconds"] for run in runs.values()),
                "runs": list(runs.values()),
            }
            self.write_artifact("timing.json", ledger)
            return ledger

    def load_timing(self) -> dict[str, Any] | None:
        return self.read_artifact("timing.json")

    def load_latest_review_result(self) -> dict | None:
        for key in reversed(self.list_artifacts("reviews/review-")):
            if re.fullmatch(r"reviews/review-[^/]+/result\.json", key):
                value = self.read_artifact(key)
                if isinstance(value, dict):
                    return value
        return None

    @staticmethod
    def batch_glossary_key(start_index: int, count: int) -> str:
        return f"{start_index}:{count}"

    def completed_batch_glossary_keys(self, chapter: int) -> set[str]:
        if not self._database_present():
            return set()
        with self._read_lock():
            conn = self._connection()
            rows = conn.execute(
                f"SELECT value FROM artifact_records WHERE {_GLOSSARY_EVENTS} AND {_EVENT_CHAPTER}=?",
                (chapter,),
            ).fetchall()
        return {
            self.batch_glossary_key(row["start_index"], row["count"])
            for row in (json.loads(value) for (value,) in rows)
            if row.get("chapter") == chapter
            and isinstance(row.get("start_index"), int)
            and isinstance(row.get("count"), int)
        }

    def log_event(self, event: str, **data: Any) -> None:
        self.append_artifact_record(
            "events.jsonl",
            {
                "ts": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                "event": event,
                **data,
            },
        )

    def list_events(self, *, event_type: str | None = None, limit: int = 200) -> list[dict]:
        with self._mutex, self._reporting_damage():
            if not self._database_present():
                return []
            rows = (
                self._connection()
                .execute(
                    """SELECT sequence,value FROM artifact_records
                WHERE key='events.jsonl'
                  AND (? IS NULL OR json_extract(value, '$.event')=?)
                ORDER BY sequence DESC LIMIT ?""",
                    (event_type, event_type, limit or -1),
                )
                .fetchall()
            )
        result = []
        for sequence, value in reversed(rows):
            record = json.loads(value)
            # Use the persisted identity, not a filtered page's position.
            record.update(_id=sequence, _ts=record.get("ts"))
            result.append(record)
        return result

    def review_event_candidates(
        self, start: datetime, stop: datetime | None
    ) -> list[tuple[str, str]]:
        """Return review identities newest-first, without loading full event payloads.

        Dates stored with offsets may differ by a day from UTC. Select that small
        superset by index; the caller resolves exact times and old truncated timestamps.
        """
        if not self._database_present():
            return []
        bounds = f"{_EVENT_DAY} >= ?"
        params = [(start.date() - timedelta(days=1)).isoformat()]
        if stop is not None:
            bounds += f" AND {_EVENT_DAY} <= ?"
            params.append((stop.date() + timedelta(days=1)).isoformat())
        with self._read_lock():
            rows = self._connection().execute(
                "SELECT json_extract(value, '$.ts'), json_extract(value, '$.review_id') "
                f"FROM artifact_records WHERE {_REVIEW_EVENTS} AND {bounds} ORDER BY sequence DESC",
                params,
            )
            return [(ts, rid) for ts, rid in rows if isinstance(ts, str) and isinstance(rid, str)]

    def _glossary(self) -> GlossaryStore:
        return GlossaryStore.from_connection(self._connection())

    def get_term(self, source: str) -> GlossaryTerm | None:
        with self._mutex, self._reporting_damage():
            if not self._database_present():
                return None
            return self._glossary().get_term(source)

    def get_terms(self, sources: list[str]) -> list[GlossaryTerm]:
        with self._mutex, self._reporting_damage():
            if not self._database_present():
                return []
            return self._glossary().get_terms(sources)

    def list_terms_page(
        self, *, q: str = "", term_type: str = "", offset: int = 0, limit: int = 100
    ) -> tuple[list[GlossaryTerm], int]:
        if not self._database_present():
            return [], 0
        with self._read_lock():
            return self._glossary().list_terms_page(
                q=q, term_type=term_type, offset=offset, limit=limit
            )

    def upsert_term(self, term: GlossaryTerm, chapter: int | None = None) -> str:
        with self.state_lock():
            return self._glossary().upsert_term(term, chapter)

    def all_terms(self) -> list[GlossaryTerm]:
        with self._mutex, self._reporting_damage():
            if getattr(self._conn_local, "conn", None) is not None:
                return self._glossary().all_terms()
            if not os.path.isfile(self.database_path):
                return []
            return GlossaryStore.load_terms_readonly(self.database_path)

    @staticmethod
    def terms_in(terms: list[GlossaryTerm], text: str) -> list[GlossaryTerm]:
        return GlossaryStore.terms_in(terms, text)

    def terms_in_text(self, text: str) -> list[GlossaryTerm]:
        return self.terms_in(self.all_terms(), text)

    def resolve_term(self, source: str, target: str) -> bool:
        with self.state_lock():
            return self._glossary().resolve_term(source, target)

    def delete_term(self, source: str) -> bool:
        with self.state_lock():
            return (
                self._connection()
                .execute("DELETE FROM glossary WHERE source=?", (source,))
                .rowcount
                > 0
            )

    def update_term(self, source: str, term: GlossaryTerm) -> bool:
        """Apply an explicit edit in place, retaining prompt order and first chapter."""
        with self.state_lock():
            cursor = self._connection().execute(
                "UPDATE glossary SET source=?, target=?, reading=?, type=?, gender=?, "
                "aliases=?, note=?, status='ok', updated_at=? WHERE source=?",
                (
                    term.source,
                    term.target,
                    term.reading,
                    term.type,
                    term.gender,
                    json.dumps(term.aliases, ensure_ascii=False),
                    term.note,
                    time.time(),
                    source,
                ),
            )
            if not cursor.rowcount:
                return False
            self._connection().execute(
                "UPDATE term_conflicts SET source=?, resolved=1 WHERE source=?",
                (term.source, source),
            )
            return True

    def mark_conflicts_resolved(self, source: str) -> None:
        with self.state_lock():
            self._glossary().mark_conflicts_resolved(source)

    def open_conflicts(self) -> list[dict]:
        with self._mutex, self._reporting_damage():
            if not self._database_present():
                return []
            return self._glossary().open_conflicts()

    def stats(self) -> dict[str, int]:
        with self._mutex, self._reporting_damage():
            if not self._database_present():
                return {"terms": 0, "open_conflicts": 0}
            return self._glossary().stats()

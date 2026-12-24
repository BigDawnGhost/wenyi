"""Local shared storage contracts, using only temporary synthetic book state."""

from __future__ import annotations

import multiprocessing
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from threading import Event

import pytest
from wenyi_core.config import Config
from wenyi_core.errors import SchemaTooNew, WenyiError
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.llm.usage import UsageSample, UsageTracker, empty_usage
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.pipeline.orchestrator import Orchestrator
from wenyi_core.review.models import ReviewOutcome
from wenyi_core.review.run_store import ReviewRunStore
from wenyi_core.storage.protocol import Storage
from wenyi_core.storage.run_store import RunStore, source_sha256
from wenyi_core.storage.sqlite import (
    SCHEMA_VERSION,
    CheckedDatabases,
    SqliteStorage,
    StorageBusyError,
)


@pytest.fixture
def document(tmp_path):
    source = tmp_path / "original.txt"
    source.write_text("Synthetic source.", encoding="utf-8")
    return Document(
        title="Synthetic",
        source_lang="en",
        target_lang="zh",
        source_path=str(source),
        fmt="text",
        meta={"epub_annotation_contexts": {"note": "source note"}},
        chapters=[
            Chapter(
                index=3,
                title="Chapter",
                href="chapter.xhtml",
                meta={"toc_entry_id": "toc-3"},
                segments=[
                    Segment(index=7, source="First", anchor="s7", meta={"babeldoc_id": 12}),
                    Segment(index=9, source="Second", target=""),
                ],
            )
        ],
    )


@pytest.fixture
def store(tmp_path):
    storage = SqliteStorage(str(tmp_path / "run"))
    yield storage
    storage.close_all()


def test_review_lookup_skips_unrelated_event_history(store):
    raw = "2025-01-02T01:00:00+08:00"
    store.append_artifact_record(
        "events.jsonl", {"ts": raw, "event": "review_started", "review_id": "r"}
    )
    conn = store._connection()
    with store.state_lock():
        conn.executemany(
            "INSERT INTO artifact_records(key,value) VALUES('events.jsonl',?)",
            [('{"event":"translation_batch"}',)] * 4000,
        )
    # A full scan takes at least one instruction per row. Bound work rather
    # than wall time, including when looking for a review that doesn't exist.
    conn.set_progress_handler(lambda: 1, 2000)
    try:
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        assert store.review_event_candidates(start, start) == [(raw, "r")]
        assert store.review_event_candidates(start.replace(year=2026), None) == []
    finally:
        conn.set_progress_handler(None, 0)


def test_glossary_checkpoint_lookup_is_indexed_by_chapter(store):
    event = "batch_glossary_extracted"
    for chapter in (1, 1.0, True):
        store.log_event(event, chapter=chapter, start_index=0, count=2)
    store.log_event(event, chapter="1", start_index=4, count=3)
    store.log_event(event, chapter=1, start_index="5", count=1)
    store.log_event(event, chapter=1, start_index=6)
    store.log_event("unrelated", chapter=1, start_index=8, count=2)
    conn = store._connection()
    with store.state_lock():
        conn.executemany(
            "INSERT INTO artifact_records(key,value) VALUES('events.jsonl',?)",
            [('{"event":"batch_glossary_extracted","chapter":2,"start_index":0,"count":1}',)]
            * 4000,
        )
    conn.set_progress_handler(lambda: 1, 2000)
    try:
        assert store.completed_batch_glossary_keys(1) == {"0:2"}
        assert store.completed_batch_glossary_keys(3) == set()
    finally:
        conn.set_progress_handler(None, 0)

    conn.execute("DROP INDEX glossary_events_by_chapter")
    with closing(SqliteStorage(store.run_dir, create=False)) as recovery:
        assert recovery.completed_batch_glossary_keys(1) == {"0:2"}
        assert not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='glossary_events_by_chapter'"
        ).fetchone()
    with closing(SqliteStorage(store.run_dir, create=False, upgrade=True)) as upgraded:
        assert upgraded.completed_batch_glossary_keys(1) == {"0:2"}
        assert conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='glossary_events_by_chapter'"
        ).fetchone()


def test_run_exit_invalidates_connections_in_reused_threads(store):
    store.write_artifact("probe.json", {"value": 1})
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(store.read_artifact, "probe.json").result(timeout=5) == {"value": 1}
        with store.lock():
            pass
        assert not store._connections
        assert pool.submit(store.read_artifact, "probe.json").result(timeout=5) == {"value": 1}
        pool.submit(store.write_artifact, "probe.json", {"value": 2}).result(timeout=5)
        pool.submit(store.close).result(timeout=5)
    assert store.read_artifact("probe.json") == {"value": 2}


def test_short_lived_event_workers_do_not_accumulate_connections(store):
    with store.lock(), ThreadPoolExecutor(max_workers=1) as resident:
        # Keep a worker alive across multiple short-lived pools, as the desktop
        # heartbeat does. Reclaiming an exited worker must not close its connection.
        connection = resident.submit(store._connection).result(timeout=5)
        for batch in range(8):
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(store.log_event, "annotation", batch=batch).result(timeout=5)
            assert len(store._connections) <= 3
        assert resident.submit(store._connection).result(timeout=5) is connection
        assert [row["batch"] for row in store.list_events()] == list(range(8))
    assert not store._connections


def test_close_all_waits_for_active_read_snapshot(store):
    store.write_artifact("probe.json", {"value": 1})
    reading, finish_read, closing = Event(), Event(), Event()

    def read():
        with store._read_lock():
            assert store.read_artifact("probe.json") == {"value": 1}
            reading.set()
            assert finish_read.wait(5)
            # A nested read must still work while close_all waits for the outer snapshot.
            return store.read_artifact("probe.json")

    def close():
        closing.set()
        store.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        reader = pool.submit(read)
        assert reading.wait(5)
        closer = pool.submit(close)
        try:
            assert closing.wait(5)
            with pytest.raises(TimeoutError):
                closer.result(timeout=0.1)
        finally:
            finish_read.set()
        assert reader.result(timeout=5) == {"value": 1}
        closer.result(timeout=5)
    assert not store._connections


def test_first_reader_uses_committed_snapshot_without_waiting_for_writer(store):
    store.write_artifact("probe.json", {"value": 1})
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.state_lock():
            store.write_artifact("probe.json", {"value": 2})
            assert pool.submit(store.read_artifact, "probe.json").result(timeout=5) == {"value": 1}
        assert pool.submit(store.read_artifact, "probe.json").result(timeout=5) == {"value": 2}
        # Closing this thread's connection must not close the worker's connection.
        store.close()
        assert pool.submit(store.read_artifact, "probe.json").result(timeout=5) == {"value": 2}


@pytest.mark.parametrize("close_method", ["close", "close_all"])
def test_cannot_close_inside_read_snapshot(store, close_method):
    with store._read_lock():
        with pytest.raises(RuntimeError, match="read snapshot"):
            getattr(store, close_method)()
        assert store.read_artifact("missing.json") is None


@pytest.mark.parametrize("published", [False, True])
def test_initialization_retry_preserves_preparation_and_recovers_usage(store, published):
    tracker = UsageTracker()
    tracker.record("fast", UsageSample(10, 5, 15), stage="analysis")
    ledger = tracker.summary()
    key = "preparation/analysis/source-bound.json"
    store.begin_initialization("a" * 64)
    store.write_artifact(key, {"style": "restrained"})
    store.prepare_usage_commit({"usage.json": ledger})
    if published:
        store.save_usage(ledger)
    for _ in range(2):
        store.begin_initialization("a" * 64)
        assert store.load_usage() == ledger
        assert store.read_artifact("usage-pending.json") is None
        assert store.read_artifact(key) == {"style": "restrained"}
    store.begin_initialization("b" * 64)
    assert store.load_usage() is None
    assert store.read_artifact(key) is None


def test_missing_discovery_never_creates_state(tmp_path):
    root = tmp_path / "missing"
    store = SqliteStorage(str(root), create=False)
    assert isinstance(store, Storage)
    assert not store.exists()
    assert store.read_artifact("test-state.json") is None
    assert store.all_terms() == []
    assert store.list_artifacts() == []
    assert store.read_artifact_records("events.jsonl") == []
    assert store.stats() == {"terms": 0, "open_conflicts": 0}
    with pytest.raises(FileNotFoundError, match="not initialized"):
        store.load_manifest()
    with pytest.raises(FileNotFoundError):
        store.write_artifact("test-state.json", {})
    store.close()
    assert not root.exists()


def test_events_keep_persisted_identity_and_legacy_payload(store):
    from datetime import datetime, timedelta

    legacy = {"ts": "2025-01-01T08:00:00+08:00", "event": "review_started", "review_id": "old"}
    store.append_artifact_record("events.jsonl", legacy)
    store.append_artifact_record("other.jsonl", {"event": "unrelated"})
    store.log_event("checkpoint", chapter=3)
    store.log_event("review_started", review_id="new")
    records = store.read_artifact_records("events.jsonl")
    events = store.list_events(limit=0)
    assert [row["_id"] for row in events] == [1, 3, 4]
    assert {k: v for k, v in events[0].items() if not k.startswith("_")} == legacy
    assert events[0]["_ts"] == legacy["ts"]
    timestamp = datetime.fromisoformat(events[-1]["_ts"])
    assert timestamp.utcoffset() == timedelta(0)
    assert len(events[-1]["_ts"].split(".")[1].split("+")[0]) == 6
    assert store.list_events(limit=2) == events[-2:]
    assert store.list_events(event_type="review_started", limit=1) == events[-1:]
    assert store.list_events(event_type="missing") == []
    store.close()
    assert store.list_events(limit=0) == events
    assert store.read_artifact_records("events.jsonl") == records


def test_discovery_waits_for_initial_schema_commit(tmp_path, monkeypatch):
    import sqlite3
    from concurrent.futures import TimeoutError
    from threading import Event

    root = tmp_path / "initializing"
    schema_started, allow_commit, read_started = Event(), Event(), Event()
    real_connect = sqlite3.connect

    class PausingConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if sql.startswith("CREATE TABLE IF NOT EXISTS artifacts"):
                schema_started.set()
                assert allow_commit.wait(5)
            return super().execute(sql, *args, **kwargs)

    def connect(*args, **kwargs):
        return real_connect(*args, factory=PausingConnection, **kwargs)

    def discover():
        reader = SqliteStorage(str(root), create=False)
        try:
            read_started.set()
            return reader.exists()
        finally:
            reader.close()

    monkeypatch.setattr(sqlite3, "connect", connect)
    with ThreadPoolExecutor(max_workers=2) as executor:
        creation = executor.submit(SqliteStorage, str(root))
        assert schema_started.wait(5)
        assert (root / "state.sqlite3").is_file()
        try:
            discovery = executor.submit(discover)
            assert read_started.wait(5)
            with pytest.raises(TimeoutError):
                discovery.result(timeout=0.1)
        finally:
            allow_commit.set()
            creation.result(timeout=5).close()
        # An initialized schema without a committed manifest is not yet a book.
        assert discovery.result(timeout=5) is False


def test_stage_manifest_last_and_all_major_state(store, document):
    digest = source_sha256(document.source_path)
    store.begin_initialization(digest)
    manifest = store.stage_document(document)
    assert not store.exists()
    assert store.load_chapter(3) == document.chapters[0]
    assert store.load_annotation_contexts() == {"note": "source note"}
    assert "epub_annotation_contexts" not in manifest["meta"]
    for name in ("analysis", "usage"):
        getattr(store, f"save_{name}")({"name": name})
        assert getattr(store, f"load_{name}")() == {"name": name}
    store.upsert_term(GlossaryTerm("First", "第一"), chapter=3)
    assert not store.exists()
    store.save_manifest(manifest)
    store.finish_initialization()
    assert store.exists()
    assert store.pending_chapters() == [3]
    assert store.ensure_source_identity(document.source_path) == digest
    with pytest.raises(ValueError, match="does not match"):
        store.ensure_source_identity(document.source_path, actual_sha256="0" * 64)
    assert store.load_chapter(3).segments[0].target is None
    assert store.load_chapter(3).segments[1].target == ""
    store.save_chapter_with_status(document.chapters[0], "done")
    assert store.pending_chapters() == []
    store.record_timing({"id": "one", "elapsed_seconds": 3})
    store.record_timing({"id": "one", "elapsed_seconds": 4})
    store.record_timing({"id": "two", "elapsed_seconds": 2})
    assert store.load_timing()["total_seconds"] == 6
    store.close()
    manifest["chapters"][0]["status"] = "done"
    assert store.load_manifest() == manifest
    assert store.load_chapter(3) == document.chapters[0]
    assert {p.name for p in Path(store.run_dir).iterdir()} <= {
        ".schema.lock",
        "state.sqlite3",
        "state.sqlite3-wal",
        "state.sqlite3-shm",
    }


@pytest.mark.parametrize("matching_source", [True, False])
def test_initialization_preserves_only_matching_source_preview(store, document, matching_source):
    digest = source_sha256(document.source_path)
    parsed = {
        "source_sha256": digest if matching_source else "0" * 64,
        "document": document.model_dump(mode="json"),
    }
    store.write_artifact("parsed_document.json", parsed)
    store.write_artifact("preview.json", {"title": document.title})
    store.write_artifact("analysis.json", {"stale": True})
    for _attempt in range(2):
        store.begin_initialization(digest)
        assert store.read_artifact("parsed_document.json") == (parsed if matching_source else None)
        assert store.read_artifact("preview.json") == (
            {"title": document.title} if matching_source else None
        )
        assert store.load_analysis() is None
        assert not store.exists()


def test_initialization_failure_retry_and_source_isolation(store, document, monkeypatch):
    digest = source_sha256(document.source_path)
    store.begin_initialization(digest)
    store.stage_document(document)
    store.save_analysis({"stale": True})
    store.upsert_term(GlossaryTerm("stale", "old"))
    store.log_event("failed")
    store.write_artifact("reviews/review-1/result.json", {"failed": True})
    cache = Path(store.source_dir) / "cache.bin"
    cache.parent.mkdir()
    cache.write_bytes(b"expensive parser cache")
    store.begin_initialization(digest)
    assert store.load_analysis() is None
    assert store.all_terms() == []
    with pytest.raises(FileNotFoundError):
        store.load_chapter(3)
    assert len(store.list_events()) == 1
    assert store.load_latest_review_result() == {"failed": True}
    store.begin_initialization("0" * 64)
    assert store.list_events() == []
    assert store.load_latest_review_result() is None
    assert cache.read_bytes() == b"expensive parser cache"

    def fail(_manifest):
        raise RuntimeError("manifest failed")

    monkeypatch.setattr(store, "save_manifest", fail)
    with pytest.raises(RuntimeError, match="manifest failed"):
        store.init_from_document(document)
    assert not store.exists()
    with pytest.raises(FileNotFoundError):
        store.load_chapter(3)


def test_outer_transaction_includes_glossary_and_nested_rollback(store, document):
    store.init_from_document(document)
    reader = SqliteStorage(store.run_dir, create=False)
    try:
        with pytest.raises(RuntimeError):
            with store.state_lock():
                store.write_artifact("test-state.json", {"temporary": True})
                store.upsert_term(GlossaryTerm("First", "第一"))
                store.upsert_term(GlossaryTerm("First", "另译"))
                chapter = store.load_chapter(3)
                chapter.segments[0].target = "Uncommitted"
                store.save_chapter_with_status(chapter, "done")
                assert reader.read_artifact("test-state.json") is None
                assert reader.get_term("First") is None
                assert reader.load_chapter(3).segments[0].target is None
                assert reader.chapter_statistics()[0]["status"] == "pending"
                snapshot = reader.create_export_snapshot(
                    actual_sha256=source_sha256(document.source_path)
                )
                assert snapshot.load_chapter(3).segments[0].target is None
                raise RuntimeError("rollback")
        assert store.read_artifact("test-state.json") is None
        assert store.stats() == {"terms": 0, "open_conflicts": 0}
        with store.state_lock():
            store.write_artifact("test-state.json", {"kept": True})
            with pytest.raises(ValueError):
                with store.state_lock():
                    store.write_artifact("test-state.json", {"discarded": True})
                    raise ValueError("inner")
            assert store.read_artifact("test-state.json") == {"kept": True}
        assert reader.read_artifact("test-state.json") == {"kept": True}
    finally:
        reader.close()


@pytest.mark.parametrize("key", ["", "../x", "/x", "a/../x", "a//x", "a\\x", "C:/x", "a/./x"])
def test_artifact_key_validation(store, key):
    for operation in (
        lambda: store.write_artifact(key, {}),
        lambda: store.read_artifact(key),
        lambda: store.delete_artifact(key),
        lambda: store.append_artifact_record(key, {}),
        lambda: store.read_artifact_records(key),
    ):
        with pytest.raises(ValueError, match="Artifact key"):
            operation()


def test_artifact_prefix_append_order_and_review_recovery(store):
    for key in ("reviews/review-1/result.json", "reviews/review-2/result.json", "review_X"):
        store.write_artifact(key, {"key": key})
    assert store.list_artifacts("reviews/review-1/") == ["reviews/review-1/result.json"]
    store.write_artifact("review_%/a", 1)
    assert store.list_artifacts("review_%") == ["review_%/a"]
    assert store.load_latest_review_result() == {"key": "reviews/review-2/result.json"}
    for index in range(20):
        store.append_artifact_record("reviews/review-2/rounds.jsonl", {"index": index})
    store.write_artifact("reviews/review-2/autofix/publication.json", {"status": "pending"})
    store.close()
    assert store.read_artifact_records("reviews/review-2/rounds.jsonl") == [
        {"index": index} for index in range(20)
    ]
    assert store.read_artifact("reviews/review-2/autofix/publication.json") == {"status": "pending"}
    store.delete_artifact("reviews/review-2/rounds.jsonl")
    assert store.read_artifact_records("reviews/review-2/rounds.jsonl") == []
    assert "reviews/review-2/rounds.jsonl" not in store.list_artifacts()
    store.log_event("batch_glossary_extracted", chapter=3, start_index=7, count=2)
    assert store.completed_batch_glossary_keys(3) == {"7:2"}
    store.log_event("other", chapter=3)
    assert len(store.list_events(event_type="batch_glossary_extracted")) == 1
    assert store.list_events(limit=1)[0]["event"] == "other"


def test_usage_commit_is_atomic_idempotent_and_detects_interference(store):
    tracker = UsageTracker()
    tracker.record("fast", UsageSample(10, 5, 15))
    usage = tracker.summary()
    store.save_usage(empty_usage())
    store.prepare_usage_commit({"usage.json": usage, "reviews/review-1/usage.json": usage})
    store.close()
    store.recover_usage()
    store.recover_usage()
    assert store.load_usage() == usage
    assert store.read_artifact("reviews/review-1/usage.json") == usage
    assert store.read_artifact("usage-pending.json") is None
    store.prepare_usage_commit({"reviews/review-2/usage.json": usage, "usage.json": usage})
    store.save_usage(empty_usage())
    with pytest.raises(ValueError, match="changed outside"):
        store.recover_usage()
    assert store.read_artifact("reviews/review-2/usage.json") is None
    assert store.read_artifact("usage-pending.json") is not None
    with pytest.raises(ValueError, match="Invalid usage"):
        store.prepare_usage_commit({"test-state.json": usage})


def test_glossary_rules_and_wal_readonly_snapshot(store):
    term = GlossaryTerm("Ann", "安", aliases=["Annie"])
    assert store.upsert_term(term, chapter=3) == "inserted"
    assert store.upsert_term(GlossaryTerm("Ann", "安", aliases=["Anne"])) == "unchanged"
    assert store.upsert_term(GlossaryTerm("Ann", "安妮"), chapter=4) == "conflict"
    assert store.get_term("Ann").target == "安"
    assert store.get_term("Ann").first_chapter == 3
    # Stored aliases keep their place in the prompt line; new ones are appended.
    assert store.get_term("Ann").aliases == ["Annie", "Anne"]
    assert store.terms_in_text("Anna") == []
    assert len(store.terms_in_text("Annie")) == 1
    snapshot = SqliteStorage(store.run_dir, create=False)
    paths = [Path(store.database_path), Path(store.database_path + "-wal")]
    before = [(path.stat().st_mtime_ns, path.read_bytes()) for path in paths]
    assert snapshot.all_terms() == store.all_terms()
    assert [(path.stat().st_mtime_ns, path.read_bytes()) for path in paths] == before
    # The read-only snapshot must not have opened a writable connection; it
    # answers from the existing file instead.
    assert getattr(snapshot._conn_local, "conn", None) is None
    store.resolve_term("Ann", "安妮")
    store.mark_conflicts_resolved("Ann")
    assert store.open_conflicts() == []
    assert store.stats() == {"terms": 1, "open_conflicts": 0}
    assert store.delete_term("Ann")
    assert not store.delete_term("Ann")


def test_export_snapshot_is_consistent_and_detached(store, document):
    manifest = store.init_from_document(document)
    snapshot = store.create_export_snapshot(actual_sha256=manifest["source_sha256"])
    chapter = store.load_chapter(3)
    chapter.segments[0].target = "new"
    store.save_chapter_with_status(chapter, "done")
    assert snapshot.load_chapter(3).segments[0].target is None
    assert snapshot.load_manifest()["chapters"][0]["status"] == "pending"
    snapshot.load_chapter(3).segments[0].target = "accidental"
    assert snapshot.load_chapter(3).segments[0].target is None
    assert snapshot.source_dir == store.source_dir
    with pytest.raises(ValueError, match="does not match"):
        store.create_export_snapshot(actual_sha256="0" * 64)


def _lock_attempt(run_dir, kind, queue):
    storage = SqliteStorage(run_dir, create=False)
    try:
        lock = {
            "run": lambda: storage.lock(False),
            "export": lambda: storage.export_lock(1, False),
            "history": lambda: storage.export_history_lock(False),
        }[kind]()
        with lock:
            queue.put("acquired")
    except StorageBusyError:
        queue.put("busy")
    finally:
        storage.close()


@pytest.mark.parametrize("kind", ["run", "export", "history"])
def test_cross_process_workflow_lock_contention(store, kind):
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    make_lock = {
        "run": lambda: store.lock(False),
        "export": lambda: store.export_lock(1, False),
        "history": lambda: store.export_history_lock(False),
    }[kind]
    lock = make_lock()
    with lock:
        child = context.Process(target=_lock_attempt, args=(store.run_dir, kind, queue))
        child.start()
        try:
            assert queue.get(timeout=15) == "busy"
        finally:
            child.join(timeout=15)
        assert child.exitcode == 0
        # Long locks must not retain a SQLite write transaction.
        other = SqliteStorage(store.run_dir, create=False)
        other.write_artifact("test-state.json", {"independent": True})
        other.close()
    with make_lock():
        pass
    queue.close()


def test_export_history_lock_is_independent_of_rendering_and_other_projects(store, tmp_path):
    other = SqliteStorage(store.run_dir, create=False)
    unrelated = SqliteStorage(str(tmp_path / "unrelated"))
    try:
        with store.export_history_lock(), store.export_history_lock(False):
            with other.assemble_lock(), other.export_lock(1, False), other.lock(False):
                other.write_artifact("test-state.json", {"rendering": True})
            with unrelated.export_history_lock(False):
                pass
            with pytest.raises(StorageBusyError):
                with other.export_history_lock(False):
                    pass
    finally:
        other.close()
        unrelated.close()


def test_run_lock_reenters_only_on_the_owning_thread(store):
    def contender():
        with pytest.raises(StorageBusyError):
            with store.lock(False):
                pass

    with store.lock():
        with store.state_lock():
            with store.lock(False):
                store.write_artifact("test-state.json", {"nested": True})
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(contender).result(timeout=5)
        other = SqliteStorage(store.run_dir, create=False)
        try:
            with pytest.raises(StorageBusyError):
                with other.lock(False):
                    pass
        finally:
            other.close()
    assert store.read_artifact("test-state.json") == {"nested": True}


def test_export_lock_uses_the_api_integer_identity(store):
    with store.export_lock(1):
        with store.export_lock(1, False), store.export_lock(2, False):
            pass
    for invalid in (True, False, 0, -1, "1", None):
        with pytest.raises(ValueError, match="export"):
            store.export_lock(invalid)


def test_run_lock_compatible_with_legacy_runstore(store):
    legacy = RunStore(store.run_dir)
    with legacy.lock():
        with pytest.raises(StorageBusyError):
            with store.lock(False):
                pass
    with legacy.assemble_lock():
        with pytest.raises(StorageBusyError):
            with store._file_lock(".assemble.lock", blocking=False):
                pass


def test_threads_and_instances_serialize_state_and_event_appends(store):
    def work(index):
        other = store if index % 2 else SqliteStorage(store.run_dir, create=False)
        try:
            for _ in range(5):
                with other.state_lock():
                    value = other.read_artifact("test-state.json") or {"count": 0}
                    other.write_artifact("test-state.json", {"count": value["count"] + 1})
                other.log_event("thread", worker=index)
        finally:
            if other is not store:
                other.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(work, range(8)))
    assert store.read_artifact("test-state.json") == {"count": 40}
    assert len(store.list_events(limit=0)) == 40
    assert store._connection().execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert store._connection().execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert store._connection().execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_compact_chapter_statistics_track_atomic_edits(store, document, monkeypatch):
    document.chapters[0].segments.extend(
        [
            Segment(index=10, source="", target="ignored"),
            Segment(index=11, source="Heading", kind="heading", target="ignored"),
            Segment(index=12, source=" ", target=""),
        ]
    )
    manifest = store.init_from_document(document)
    manifest["chapters"][0]["title_translated"] = "第一章"
    store.save_manifest(manifest)
    chapter = store.load_chapter(3)
    chapter.segments[0].target = "First translation"
    chapter.meta["review"] = {"manual": True}
    with pytest.raises(RuntimeError):
        with store.state_lock():
            store.save_chapter_with_status(chapter, "done")
            raise RuntimeError("rollback summary too")
    assert store.chapter_statistics()[0]["target_word_count"] == 2
    store.save_chapter_with_status(chapter, "done")
    monkeypatch.setattr(store, "load_chapter", lambda _: pytest.fail("loaded chapter body"))
    assert store.chapter_statistics() == [
        {
            "index": 3,
            "title": "Chapter",
            "title_translated": "第一章",
            "status": "done",
            "word_count": 3,
            "target_word_count": 3,
            "meta": chapter.meta,
        }
    ]


def test_compact_statistics_count_all_nonblank_sources(store, document):
    document.chapters[0].segments = [
        Segment(index=0, source="Heading", kind="heading", target=""),
        Segment(index=1, source="Body"),
        Segment(index=2, source=" \t\u3000", target="ignored"),
        Segment(index=3, source="", target="ignored"),
        Segment(index=4, source="\n"),
    ]
    store.init_from_document(document)
    assert store.chapter_statistics()[0]["word_count"] == 2
    assert store.chapter_statistics()[0]["target_word_count"] == 1


@pytest.mark.parametrize("version", [0, 1])
def test_legacy_statistics_read_without_writing_then_upgrade_atomically(
    store, document, monkeypatch, version
):
    document.chapters[0].segments.append(
        Segment(index=10, source="Heading", kind="heading", target="")
    )
    store.init_from_document(document)
    original = store.read_artifact("chapters/ch3.json")
    store.close_all()
    with sqlite3.connect(store.database_path) as connection:
        connection.execute(f"PRAGMA user_version={version}")
        connection.execute("UPDATE chapter_statistics SET word_count=999, target_word_count=999")
    reader = SqliteStorage(store.run_dir, create=False)
    try:
        assert reader.chapter_statistics()[0]["word_count"] == 3
        assert reader.chapter_statistics()[0]["target_word_count"] == 2
    finally:
        reader.close()
    with sqlite3.connect(store.database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == version
        assert connection.execute("SELECT word_count FROM chapter_statistics").fetchone()[0] == 999
    writer = SqliteStorage(store.run_dir)
    try:
        assert writer.read_artifact("chapters/ch3.json") == original
        monkeypatch.setattr(
            writer, "_load_chapter", lambda *args: pytest.fail("decoded an upgraded chapter")
        )
        assert writer.chapter_statistics()[0]["word_count"] == 3
        assert writer.chapter_statistics()[0]["target_word_count"] == 2
    finally:
        writer.close()


def test_raw_chapter_artifact_write_cannot_leave_a_stale_summary(store, document):
    store.init_from_document(document)
    chapter = document.chapters[0].model_copy(deep=True)
    chapter.segments[0].target = "New"
    store.write_artifact("chapters/ch3.json", chapter.model_dump())
    assert store.chapter_statistics()[0]["target_word_count"] == 2
    with pytest.raises(RuntimeError):
        with store.state_lock():
            chapter.segments[0].target = None
            store.write_artifact("chapters/ch3.json", chapter.model_dump())
            raise RuntimeError("rollback body and invalidation")
    assert store.chapter_statistics()[0]["target_word_count"] == 2


def test_statistics_upgrade_failure_preserves_old_version_and_rows(store, document, monkeypatch):
    store.init_from_document(document)
    store.close_all()
    with sqlite3.connect(store.database_path) as connection:
        connection.execute("PRAGMA user_version=1")
        before = connection.execute("SELECT * FROM chapter_statistics").fetchall()

    def fail(*args):
        raise RuntimeError("Interrupted summary rebuild")

    with monkeypatch.context() as patch:
        patch.setattr(SqliteStorage, "_save_chapter_statistics", fail)
        with pytest.raises(RuntimeError, match="Interrupted"):
            SqliteStorage(store.run_dir)
    with sqlite3.connect(store.database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("SELECT * FROM chapter_statistics").fetchall() == before
    recovered = SqliteStorage(store.run_dir)
    try:
        assert recovered.chapter_statistics()[0]["word_count"] == 2
    finally:
        recovered.close()


def test_compact_snapshot_keeps_manifest_counts_and_review_in_one_commit(store, document):
    document.chapters.append(document.chapters[0].model_copy(update={"index": 1}, deep=True))
    store.init_from_document(document)
    store.write_artifact("reviews/latest/result.json", {"status": "running"})

    def publish():
        try:
            with store.state_lock():
                chapter = store.load_chapter(1)
                chapter.segments[0].target = "New translation"
                chapter.meta["review_invalidated_at"] = "2026-01-01T00:00:00Z"
                store.save_chapter_with_status(chapter, "done")
                manifest = store.load_manifest()
                manifest["chapters"][1]["title_translated"] = "New title"
                store.save_manifest(manifest)
                store.write_artifact("reviews/latest/result.json", {"status": "completed"})
        finally:
            store.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.read_chapter_statistics_snapshot() as chapters:
            assert next(chapters)["index"] == 3
            pool.submit(publish).result(timeout=5)
            summary = next(chapters)
            assert summary["index"] == 1
            assert summary["status"] == "pending"
            assert summary["target_word_count"] == 1
            assert summary["title_translated"] is None
            assert "review_invalidated_at" not in summary["meta"]
            assert store.read_artifact("reviews/latest/result.json")["status"] == "running"
        with pytest.raises(StopIteration):
            next(chapters)
    summary = store.chapter_statistics()[1]
    assert summary["status"] == "done"
    assert summary["target_word_count"] == 2
    assert summary["title_translated"] == "New title"
    assert summary["meta"]["review_invalidated_at"] == "2026-01-01T00:00:00Z"


def test_segment_revisions_manual_polish_and_rollback(store, document):
    store.init_from_document(document)
    assert store.load_segment_history(3, 7) == []
    assert store.load_segment_history(3, 9)[0]["after"] == ""
    chapter = store.load_chapter(3)
    chapter.segments[0].target_before_polish = "draft"
    chapter.segments[0].target = "polished"
    store.save_chapter(chapter)
    history = store.load_segment_history(3, 7)
    assert [(row["kind"], row["before"], row["after"]) for row in history] == [
        ("polish", "draft", "polished"),
        ("translation", None, "draft"),
    ]
    assert all(row["created_at"] and row["id"].startswith("revision-") for row in history)
    store.save_chapter(chapter)
    assert store.load_segment_history(3, 7) == history
    chapter.segments[0].target = ""
    with pytest.raises(RuntimeError):
        with store.state_lock():
            store.save_chapter(chapter, revision_kind="manual")
            raise RuntimeError("discard edit and revision")
    assert store.load_segment_history(3, 7) == history
    store.save_chapter(chapter, revision_kind="manual")
    store.log_event(
        "manual_translation_edited",
        chapter=3,
        index=7,
        before="polished",
        after="",
        history_recorded=True,
    )
    assert len(store.load_segment_history(3, 7)) == 3
    assert store.load_segment_history(3, 7)[0]["kind"] == "manual"
    assert store.load_chapter(3) == chapter
    with pytest.raises(KeyError, match="segment not found"):
        store.load_segment_history(3, 888)
    store.close()
    assert len(store.load_segment_history(3, 7)) == 3


def test_glossary_explicit_edit_preserves_order_and_rolls_back(store):
    store.upsert_term(GlossaryTerm("first", "one"), chapter=3)
    store.upsert_term(GlossaryTerm("second", "two"))
    store.upsert_term(GlossaryTerm("first", "conflict"))
    with pytest.raises(RuntimeError):
        with store.state_lock():
            store.update_term("first", GlossaryTerm("renamed", "edited"))
            raise RuntimeError("rollback edit")
    assert store.get_term("renamed") is None
    assert len(store.open_conflicts()) == 1
    assert store.update_term("first", GlossaryTerm("renamed", "edited", aliases=["alias"]))
    assert [term.source for term in store.all_terms()] == ["renamed", "second"]
    assert store.get_term("renamed").first_chapter == 3
    assert store.get_term("renamed").status == "ok"
    assert store.open_conflicts() == []
    assert not store.update_term("missing", GlossaryTerm("missing", "none"))


def test_review_store_resumes_checkpoints_and_chunks_without_files(store, document):
    store.init_from_document(document)
    review = ReviewRunStore(store.run_dir, storage=store)
    review.start(reviewed_content_digest="digest", metadata={"config": {"rounds": 2}})
    review.mark_chunk_done("r1-ch3-base0-n2", {"initial_issues": [{"index": 0, "note": "check"}]})
    review.save_checkpoint({"round": 1, "phase": "scan_done"})
    with review.round_scope(1):
        review.write_json("shadow.json", {"targets": ["影子", ""]})
    review.mark_interrupted()
    store.close()
    resumed = ReviewRunStore.find_resumable(
        store.run_dir, content_digest="digest", config={"rounds": 2}, storage=store
    )
    assert resumed is not None
    assert resumed.review_id == review.review_id
    assert resumed.load_checkpoint() == {"round": 1, "phase": "scan_done"}
    assert resumed.load_chunk_result("r1-ch3-base0-n2") == {
        "initial_issues": [{"index": 0, "note": "check"}]
    }
    resumed.rebuild_snapshots_from_chunks(1)
    assert resumed.result_snapshots()[0][0]["note"] == "check"
    with resumed.round_scope(1):
        assert resumed.load_json("shadow.json") == {"targets": ["影子", ""]}
    resumed.log_event("continued")
    events = store.read_artifact_records(f"reviews/{review.review_id}/events.jsonl")
    assert [row["seq"] for row in events] == list(range(1, len(events) + 1))
    assert store.load_chapter(3) == document.chapters[0]
    assert not Path(store.reviews_dir).exists()


def _process_writes(run_dir, worker):
    store = SqliteStorage(run_dir, create=False)
    try:
        for sequence in range(10):
            with store.state_lock():
                counter = store.read_artifact("test-state.json") or {"count": 0}
                store.write_artifact("test-state.json", {"count": counter["count"] + 1})
                store.log_event("process", worker=worker, sequence=sequence)
    finally:
        store.close()


def _process_abandon_transaction(run_dir):
    store = SqliteStorage(run_dir, create=False)
    with store.state_lock():
        store.write_artifact("test-state.json", {"uncommitted": True})
        store.upsert_term(GlossaryTerm("uncommitted", "discard"))
        os._exit(0)


def test_process_writers_and_crash_recovery(store):
    context = multiprocessing.get_context("spawn")
    children = [
        context.Process(target=_process_writes, args=(store.run_dir, worker)) for worker in range(2)
    ]
    for child in children:
        child.start()
    for child in children:
        child.join(timeout=15)
        assert child.exitcode == 0
    assert store.read_artifact("test-state.json") == {"count": 20}
    events = store.list_events(limit=0)
    for worker in range(2):
        assert [row["sequence"] for row in events if row["worker"] == worker] == list(range(10))
    child = context.Process(target=_process_abandon_transaction, args=(store.run_dir,))
    child.start()
    child.join(timeout=15)
    assert child.exitcode == 0
    assert store.read_artifact("test-state.json") == {"count": 20}
    assert store.get_term("uncommitted") is None
    store.write_artifact("test-state.json", {"after_crash": True})


def test_legacy_json_is_not_imported(tmp_path):
    root = tmp_path / "legacy"
    root.mkdir()
    legacy = root / "manifest.json"
    legacy.write_text('{"title": "legacy"}', encoding="utf-8")
    readonly = SqliteStorage(str(root), create=False)
    assert not readonly.exists()
    assert sorted(path.name for path in root.iterdir()) == ["manifest.json"]
    storage = SqliteStorage(str(root))
    try:
        assert not storage.exists()
        assert legacy.read_text(encoding="utf-8") == '{"title": "legacy"}'
    finally:
        storage.close()


@pytest.mark.parametrize("boundary", ["index", "chapter"])
def test_autofix_publication_recovers_without_changing_manifest(
    store, document, tmp_path, monkeypatch, boundary
):
    document.chapters[0].segments = [Segment(index=0, source="Source.", target="Before.")]
    manifest = store.init_from_document(document)
    debug = ReviewRunStore(store.run_dir, storage=store)
    debug.start(reviewed_content_digest="baseline", metadata={})
    result = debug.finish(
        status="completed",
        termination="clean_confirmed",
        summary={"issue_count": 0, "change_count": 1, "review_round_count": 1},
        issues=[],
        changes=[{"chapter": 3, "index": 0, "suggested_target": "After."}],
    )
    debug.write_json("rounds/final/unresolved_issues.json", [])
    outcome = ReviewOutcome(run_dir=debug.run_dir, result=result, usage={})
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {"review_autofix": True, "review_concurrency": 1},
            "paths": {"state_dir": str(tmp_path / "unused")},
        }
    )
    first = Orchestrator(config, client=FakeClient())._review_autofix
    original_save = store.save_chapter
    original_write = ReviewRunStore.write_json

    def save(chapter):
        original_save(chapter)
        if boundary == "chapter":
            raise KeyboardInterrupt("publication boundary")

    def write(review, name, data):
        path = original_write(review, name, data)
        if boundary == "index" and name == "autofix/index.json":
            raise KeyboardInterrupt("publication boundary")
        return path

    with monkeypatch.context() as patcher:
        patcher.setattr(store, "save_chapter", save)
        patcher.setattr(ReviewRunStore, "write_json", write)
        with pytest.raises(KeyboardInterrupt, match="publication boundary"):
            first.run(store, outcome, [])
    store.close()
    client = FakeClient()
    resumed = Orchestrator(config, client=client)._review_autofix
    assert resumed.resume_pending(store) is not None
    assert store.load_chapter(3).segments[0].target == "After."
    assert store.load_manifest() == manifest
    usage = store.load_usage()
    assert resumed.resume_pending(store) is None
    assert store.load_usage() == usage
    assert client.calls == []
    assert not Path(store.reviews_dir).exists()


@pytest.mark.parametrize("cleared", ["", None])
def test_manifest_title_edit_reload_and_export_snapshot(store, document, cleared):
    document.chapters[0].meta["title_translated"] = "Old title"
    manifest = store.init_from_document(document)
    manifest["chapters"][0]["title_translated"] = "Manual title"
    store.save_manifest(manifest)
    store.close()
    assert store.load_chapter(3).meta["title_translated"] == "Manual title"
    snapshot = store.create_export_snapshot(actual_sha256=manifest["source_sha256"])
    assert snapshot.load_chapter(3).meta["title_translated"] == "Manual title"
    assert store.chapter_statistics()[0]["title_translated"] == "Manual title"
    manifest["chapters"][0]["title_translated"] = cleared
    store.save_manifest(manifest)
    store.close()
    assert "title_translated" not in store.load_chapter(3).meta
    cleared_snapshot = store.create_export_snapshot(actual_sha256=manifest["source_sha256"])
    assert "title_translated" not in cleared_snapshot.load_chapter(3).meta
    assert store.chapter_statistics()[0]["title_translated"] is None
    assert snapshot.load_chapter(3).meta["title_translated"] == "Manual title"


def test_a_new_database_records_its_schema_version(tmp_path):
    """The guard only works if the version is written where it is read."""
    run_dir = tmp_path / "run"
    SqliteStorage(str(run_dir)).close_all()
    with sqlite3.connect(run_dir / "state.sqlite3") as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_an_existing_database_is_stamped_without_losing_its_rows(tmp_path):
    """Every project written before the guard reads 0 and must upgrade in place."""
    run_dir = tmp_path / "run"
    storage = SqliteStorage(str(run_dir))
    storage.write_artifact("probe.json", {"value": 1})
    storage.close_all()
    with sqlite3.connect(run_dir / "state.sqlite3") as connection:
        connection.execute("PRAGMA user_version = 0")
        connection.commit()
    upgraded = SqliteStorage(str(run_dir))
    assert upgraded.read_artifact("probe.json") == {"value": 1}
    upgraded.close_all()
    with sqlite3.connect(run_dir / "state.sqlite3") as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_a_database_from_a_newer_build_is_refused_before_it_is_read(tmp_path):
    """An older build would write rows the newer one then reads as complete."""
    run_dir = tmp_path / "run"
    storage = SqliteStorage(str(run_dir))
    storage.write_artifact("probe.json", {"value": 1})
    storage.close_all()
    with sqlite3.connect(run_dir / "state.sqlite3") as connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        connection.commit()
    with pytest.raises(SchemaTooNew, match="newer version of Wenyi") as refused:
        SqliteStorage(str(run_dir))
    assert refused.value.code == "database_schema_too_new"
    # The refusal must not rewrite the version, or the newer build would find
    # its own database claiming to be older than it is.
    with sqlite3.connect(run_dir / "state.sqlite3") as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION + 1


def test_a_read_only_store_refuses_a_newer_database_at_the_first_read(tmp_path):
    """Read-only opens are lazy, so the refusal has to be re-raised there too."""
    run_dir = tmp_path / "run"
    SqliteStorage(str(run_dir)).close_all()
    with sqlite3.connect(run_dir / "state.sqlite3") as connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        connection.commit()
    reader = SqliteStorage(str(run_dir), create=False)
    with pytest.raises(SchemaTooNew):
        reader.read_artifact("manifest.json")
    reader.close()


def test_a_refused_open_leaves_no_connection_behind(tmp_path):
    """A refused open must not be tracked, or close_all would wait on it."""
    run_dir = tmp_path / "run"
    SqliteStorage(str(run_dir)).close_all()
    with sqlite3.connect(run_dir / "state.sqlite3") as connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        connection.commit()
    writer = SqliteStorage(str(run_dir), create=False)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(SchemaTooNew):
            pool.submit(writer.write_artifact, "probe.json", {"value": 1}).result(timeout=5)
    assert not writer._connections
    # Draining must still work on a store whose open was refused.
    writer.close_all()


def test_export_snapshot_reads_the_manifest_once_for_many_chapters(store, document):
    template = document.chapters[0]
    document.chapters = [
        template.model_copy(update={"index": index, "title": f"Chapter {index}"}, deep=True)
        for index in range(20)
    ]
    manifest = store.init_from_document(document)
    manifest["chapters"][5]["title_translated"] = "Fifth"
    store.save_manifest(manifest)
    reads = []
    read_artifact = store.read_artifact

    def track(key):
        reads.append(key)
        return read_artifact(key)

    store.read_artifact = track
    snapshot = store.create_export_snapshot(actual_sha256=manifest["source_sha256"])
    assert reads.count("manifest.json") == 1
    assert [entry["index"] for entry in snapshot.load_manifest()["chapters"]] == list(range(20))
    assert snapshot.load_chapter(5).meta["title_translated"] == "Fifth"
    assert "title_translated" not in snapshot.load_chapter(6).meta


def test_chapter_snapshot_is_lazy_and_preserves_manifest_order_and_titles(
    store, document, monkeypatch
):
    template = document.chapters[0]
    template.meta["title_translated"] = "Old title"
    document.chapters = [
        template.model_copy(update={"index": index}, deep=True) for index in (8, 3, 5)
    ]
    manifest = store.init_from_document(document)
    manifest["chapters"][0]["title_translated"] = "New title"
    manifest["chapters"][1]["title_translated"] = None
    store.save_manifest(manifest)
    reads, loaded = [], []
    read_artifact, load_chapter = store.read_artifact, store._load_chapter

    def read(key):
        reads.append(key)
        return read_artifact(key)

    def load(ci, entry):
        loaded.append(ci)
        return load_chapter(ci, entry)

    monkeypatch.setattr(store, "read_artifact", read)
    monkeypatch.setattr(store, "_load_chapter", load)
    with store.read_chapters_snapshot() as chapters:
        assert reads == ["manifest.json"]
        assert loaded == []
        entry, chapter = next(chapters)
        assert entry == manifest["chapters"][0]
        assert chapter.index == 8
        assert chapter.meta["title_translated"] == "New title"
        assert loaded == [8]
        remaining = list(chapters)
        assert [entry["index"] for entry, _ in remaining] == [3, 5]
        assert [chapter.index for _, chapter in remaining] == [3, 5]
        assert "title_translated" not in remaining[0][1].meta
        assert remaining[1][1].meta["title_translated"] == "Old title"
    assert reads.count("manifest.json") == 1
    assert loaded == [8, 3, 5]


def test_chapter_snapshot_is_consistent_during_concurrent_publication(store, document):
    document.chapters.append(document.chapters[0].model_copy(update={"index": 4}, deep=True))
    manifest = store.init_from_document(document)
    manifest["chapters"][1]["title_translated"] = "Before"
    store.save_manifest(manifest)

    def publish():
        try:
            with store.state_lock():
                chapter = store.load_chapter(4)
                chapter.segments[0].target = "After"
                store.save_chapter_with_status(chapter, "done")
                updated = store.load_manifest()
                updated["chapters"][1]["title_translated"] = "After"
                store.save_manifest(updated)
        finally:
            store.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.read_chapters_snapshot() as chapters:
            assert next(chapters)[1].index == 3
            pool.submit(publish).result(timeout=5)
            entry, chapter = next(chapters)
            assert entry["index"] == chapter.index == 4
            assert entry["status"] == "pending"
            assert entry["title_translated"] == chapter.meta["title_translated"] == "Before"
            assert chapter.segments[0].target is None
    with store.read_chapters_snapshot() as chapters:
        next(chapters)
        entry, chapter = next(chapters)
        assert entry["status"] == "done"
        assert entry["title_translated"] == chapter.meta["title_translated"] == "After"
        assert chapter.segments[0].target == "After"


@pytest.mark.parametrize("stop_with_error", [False, True])
def test_chapter_snapshot_closes_after_partial_iteration(store, document, stop_with_error):
    document.chapters.append(document.chapters[0].model_copy(update={"index": 4}, deep=True))
    store.init_from_document(document)
    outcome = (
        pytest.raises(RuntimeError, match="reader stopped") if stop_with_error else nullcontext()
    )
    with outcome:
        with store.read_chapters_snapshot() as chapters:
            assert next(chapters)[1].index == 3
            if stop_with_error:
                raise RuntimeError("reader stopped")
    with pytest.raises(StopIteration):
        next(chapters)
    assert store._readers == 0
    store.close()
    assert store.exists()


def test_chapter_snapshot_releases_reader_after_load_error(store, document):
    manifest = store.init_from_document(document)
    manifest["chapters"].append({"index": 4})
    store.save_manifest(manifest)
    with pytest.raises(FileNotFoundError, match="Chapter not found: 4"):
        with store.read_chapters_snapshot() as chapters:
            assert next(chapters)[1].index == 3
            next(chapters)
    with pytest.raises(StopIteration):
        next(chapters)
    assert store._readers == 0
    store.close()
    assert store.exists()


@pytest.mark.parametrize("checked", [None, CheckedDatabases()], ids=["unchecked", "checked"])
def test_open_can_retry_after_a_real_sqlite_exclusive_lock(tmp_path, checked):
    store = SqliteStorage(str(tmp_path / "run"), checked=checked)
    store.write_artifact("probe.json", {"value": 1})
    store.close_all()
    database = Path(store.database_path)
    with closing(sqlite3.connect(database, isolation_level=None)) as locker:
        # In WAL mode BEGIN EXCLUSIVE still allows readers. Use a rollback
        # journal to make the integrity check on the second connection wait.
        assert locker.execute("PRAGMA journal_mode = DELETE").fetchone() == ("delete",)
        before = database.read_bytes()
        locker.execute("BEGIN EXCLUSIVE")
        with pytest.raises(StorageBusyError, match="then retry") as raised:
            store.read_artifact("probe.json")
        assert raised.value.code == "database_busy"
        assert raised.value.retryable
        assert isinstance(raised.value.__cause__, sqlite3.OperationalError)
        assert not store._connections
        locker.rollback()
    assert database.read_bytes() == before
    assert store.read_artifact("probe.json") == {"value": 1}
    store.close_all()


def _stub_quick_check(monkeypatch, outcome):
    """Use real connections except for the integrity check result."""

    class CheckConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql == "PRAGMA quick_check":
                if isinstance(outcome, sqlite3.DatabaseError):
                    raise outcome
                return super().execute("SELECT ?", (outcome,))
            return super().execute(sql, parameters)

    connect = sqlite3.connect
    monkeypatch.setattr(
        sqlite3,
        "connect",
        lambda *args, **kwargs: connect(*args, **kwargs, factory=CheckConnection),
    )


@pytest.mark.parametrize(
    ("message", "sqlite_errorcode"),
    [
        ("database table is locked: artifacts", None),
        ("SQLite could not obtain a lock", getattr(sqlite3, "SQLITE_LOCKED_SHAREDCACHE", 262)),
    ],
    ids=["legacy-lock-message", "extended-lock-code"],
)
def test_quick_check_locked_is_retryable(store, monkeypatch, message, sqlite_errorcode):
    store.close_all()
    error = sqlite3.OperationalError(message)
    if sqlite_errorcode is not None:
        setattr(error, "sqlite_errorcode", sqlite_errorcode)
    _stub_quick_check(monkeypatch, error)

    with pytest.raises(StorageBusyError, match="then retry") as raised:
        store.read_artifact("probe.json")
    assert raised.value.code == "database_busy"
    assert raised.value.retryable
    assert raised.value.__cause__ is error


@pytest.mark.parametrize(
    "sqlite_errorcode",
    [None, getattr(sqlite3, "SQLITE_IOERR_READ", 266)],
    ids=["no-sqlite-error-code", "extended-io-error"],
)
def test_quick_check_preserves_io_exceptions(store, monkeypatch, sqlite_errorcode):
    store.write_artifact("probe.json", {"value": 1})
    store.close_all()
    database = Path(store.database_path)
    before = database.read_bytes()
    io_error = sqlite3.OperationalError("disk I/O error")
    if sqlite_errorcode is not None:
        # Python 3.10 does not expose this attribute on real SQLite exceptions.
        setattr(io_error, "sqlite_errorcode", sqlite_errorcode)

    with monkeypatch.context() as patch:
        _stub_quick_check(patch, io_error)
        with pytest.raises(sqlite3.OperationalError, match="disk I/O error") as raised:
            store.read_artifact("probe.json")
        assert raised.value is io_error
        assert not store._connections
    assert database.read_bytes() == before
    assert store.read_artifact("probe.json") == {"value": 1}


@pytest.mark.parametrize(
    "report",
    [
        "*** in database main ***\nPage 2: unable to get the page. error code=266",
        "*** in database main ***\nPage 2: failed to get page 3",
        "*** in database main ***\nFailed to read ptrmap key=4",
    ],
    ids=["extended-io-error", "uncoded-page-read-error", "uncoded-pointer-map-read-error"],
)
def test_quick_check_page_read_failure_does_not_imply_corruption(store, monkeypatch, report):
    store.close_all()
    _stub_quick_check(monkeypatch, report)

    with pytest.raises(WenyiError, match="Could not check") as raised:
        store.read_artifact("probe.json")
    assert raised.value.code == "database_integrity_check_failed"
    assert "backup" not in str(raised.value)


def test_open_rejects_a_corrupted_database_with_recovery_guidance(tmp_path):
    run_dir = tmp_path / "corrupt"
    storage = SqliteStorage(str(run_dir))
    storage.write_artifact("chapters/ch0.json", {"text": "word " * 4096})
    storage.close_all()
    database = run_dir / "state.sqlite3"
    garbage = b"this file is not a sqlite database" * 128
    database.write_bytes(garbage)
    broken = SqliteStorage(str(run_dir), create=False)
    with pytest.raises(WenyiError) as raised:
        broken._connection()
    assert raised.value.code == "database_corrupt"
    message = str(raised.value)
    assert "corrupted" in message
    assert str(database) in message
    assert "preserve a copy of the entire project directory" in message
    assert "including any SQLite sidecar files" in message
    assert "Restore from a known-good project backup" in message
    assert "delete" not in message
    with pytest.raises(WenyiError, match="corrupted"):
        SqliteStorage(str(run_dir))._connection()
    assert database.read_bytes() == garbage


def test_open_rejects_a_database_corrupted_beyond_its_header(tmp_path):
    run_dir = tmp_path / "damaged"
    storage = SqliteStorage(str(run_dir))
    storage.write_artifact("chapters/ch0.json", {"text": "word " * 8192})
    storage.close_all()
    database = run_dir / "state.sqlite3"
    _damage_artifact_table(database)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone()[0] != "ok"
    broken = SqliteStorage(str(run_dir), create=False)
    with pytest.raises(WenyiError, match="corrupted") as raised:
        broken._connection()
    assert raised.value.code == "database_corrupt"


@pytest.fixture
def full_checks(monkeypatch):
    """Record each whole-file check without replacing it."""
    checks = []
    check = sqlite3.Connection.execute

    class CountingConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql == "PRAGMA quick_check":
                checks.append(sql)
            return check(self, sql, parameters)

    connect = sqlite3.connect
    monkeypatch.setattr(
        sqlite3,
        "connect",
        lambda *args, **kwargs: connect(*args, **kwargs, factory=CountingConnection),
    )
    return checks


def _damage_artifact_table(database: Path) -> None:
    """Break the table in place, so the file keeps its identity, header and schema."""
    with closing(sqlite3.connect(database)) as connection:
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        root_page = connection.execute(
            "SELECT rootpage FROM sqlite_master WHERE name = 'artifacts'"
        ).fetchone()[0]
    with database.open("r+b") as handle:
        handle.seek((root_page - 1) * page_size)
        handle.write(b"\x00")  # An invalid B-tree page type.


def test_stores_sharing_checked_databases_check_each_file_once(tmp_path, full_checks):
    checked = CheckedDatabases()
    first = SqliteStorage(str(tmp_path / "first"), checked=checked)
    first.write_artifact("probe.json", {"value": 1})
    # Another thread's connection and a later store of the same project both reuse the result.
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(first.read_artifact, "probe.json").result() == {"value": 1}
    first.close_all()
    with closing(SqliteStorage(first.run_dir, create=False, checked=checked)) as reader:
        assert reader.read_artifact("probe.json") == {"value": 1}
    assert len(full_checks) == 1

    SqliteStorage(str(tmp_path / "second"), checked=checked).close_all()
    assert len(full_checks) == 2
    # A store that shares nothing keeps checking for itself.
    SqliteStorage(first.run_dir).close_all()
    assert len(full_checks) == 3


def test_a_replaced_database_is_checked_again(tmp_path, full_checks):
    checked = CheckedDatabases()
    store = SqliteStorage(str(tmp_path / "run"), checked=checked)
    store.close_all()
    replacement = SqliteStorage(str(tmp_path / "replacement"))
    replacement.close_all()
    full_checks.clear()

    os.replace(replacement.database_path, store.database_path)
    with closing(SqliteStorage(store.run_dir, create=False, checked=checked)) as reader:
        assert reader.read_artifact("probe.json") is None
    assert len(full_checks) == 1


@pytest.mark.parametrize(
    "use",
    [
        lambda store: store.read_artifact("probe.json"),
        lambda store: store.write_artifact("probe.json", {"value": 2}),
    ],
    ids=["read", "write"],
)
def test_damage_found_after_the_check_is_explained_and_checked_again(tmp_path, full_checks, use):
    checked = CheckedDatabases()
    store = SqliteStorage(str(tmp_path / "run"), checked=checked)
    store.write_artifact("probe.json", {"value": 1})
    store.close_all()
    _damage_artifact_table(Path(store.database_path))
    full_checks.clear()

    with closing(SqliteStorage(store.run_dir, create=False, checked=checked)) as damaged:
        with pytest.raises(WenyiError, match="known-good project backup") as raised:
            use(damaged)
        assert raised.value.code == "database_corrupt"
        assert isinstance(raised.value.__cause__, sqlite3.DatabaseError)
    assert full_checks == []

    # The next open no longer trusts the earlier result and refuses the file itself.
    with closing(SqliteStorage(store.run_dir, create=False, checked=checked)) as damaged:
        with pytest.raises(WenyiError) as raised:
            damaged._connection()
    assert raised.value.code == "database_corrupt"
    assert len(full_checks) == 1


def _batch_chapters(count: int) -> list[Chapter]:
    return [
        Chapter(
            index=index,
            title=f"Chapter {index}",
            href=f"chapter-{index}.xhtml",
            segments=[
                Segment(index=0, source=f"Source {index}", anchor="a"),
                Segment(index=1, source=f"Second {index}", target=f"Target {index}"),
            ],
        )
        for index in range(count)
    ]


def test_save_chapters_upserts_every_chunk_and_retry_is_idempotent(store, monkeypatch):
    monkeypatch.setattr(SqliteStorage, "_CHAPTER_BATCH_SIZE", 2)
    chapters = _batch_chapters(5)

    store.save_chapters(chapters)

    for chapter in chapters:
        stored = store.read_artifact(f"chapters/ch{chapter.index}.json")
        assert stored is not None
        assert stored["title"] == chapter.title
    conn = store._connection()
    statistics = conn.execute(
        "SELECT chapter_index, word_count FROM chapter_statistics ORDER BY chapter_index"
    ).fetchall()
    assert [tuple(row) for row in statistics] == [(index, 2) for index in range(5)]
    revisions = conn.execute("SELECT COUNT(*) FROM segment_revisions").fetchone()[0]
    assert revisions == 5

    store.save_chapters(chapters)
    assert conn.execute("SELECT COUNT(*) FROM segment_revisions").fetchone()[0] == revisions


def test_stage_document_batches_chapter_writes(store, tmp_path, monkeypatch):
    monkeypatch.setattr(SqliteStorage, "_CHAPTER_BATCH_SIZE", 2)
    source = tmp_path / "batch-source.txt"
    source.write_text("batch source", encoding="utf-8")
    doc = Document(
        title="Batch",
        fmt="text",
        source_lang="en",
        target_lang="zh",
        source_path=str(source),
        meta={},
        chapters=_batch_chapters(5),
    )
    digest = source_sha256(doc.source_path)

    store.begin_initialization(digest)
    manifest = store.stage_document(doc, source_hash=digest)
    store.save_manifest(manifest)
    store.finish_initialization()

    for chapter in doc.chapters:
        stored = store.read_artifact(f"chapters/ch{chapter.index}.json")
        assert stored is not None
        assert stored["title"] == chapter.title

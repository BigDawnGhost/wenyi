"""Storage contracts plus actual PostgreSQL transaction and concurrency checks.

Set WENYI_TEST_DATABASE_URL to an isolated PostgreSQL service. Every module run
creates and drops its own schema; no existing project rows are touched.
"""

from __future__ import annotations

import json
import threading
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest
from api_test_support import document, initialize
from psycopg.errors import DivisionByZero
from type_helpers import must
from wenyi_api.storage_pg import PostgresStorage, ProjectBusyError
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.llm.usage import UsageSample, UsageTracker, empty_usage
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.pipeline.run.runtime_usage import UsageCoordinator
from wenyi_core.pipeline.translate.precision import PrecisionBatchExecutor
from wenyi_core.pipeline.translate.translation import TranslationService
from wenyi_core.pipeline.translate.translation_batch import BatchPlan
from wenyi_core.storage.run_store import source_sha256


def test_precision_candidates_and_guarded_publication_use_backend_storage(storage, tmp_path):
    initialize(storage, tmp_path)
    chapter = storage.load_chapter(0)
    chapter.segments[0].target = None
    chapter.segments[0].target_before_polish = None
    storage.save_chapter(chapter)
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {"translation_mode": "three_draft_synthesis"},
        }
    )
    plan = BatchPlan.capture(0, 0, chapter.text_segments, [], "", "", "", "", [[]], "")

    def handler(*_):
        return json.dumps({"translations": ["确认的自然译文"]})

    client = FakeClient(handler=handler)
    executor = PrecisionBatchExecutor(client, config)
    result = executor.execute(plan, storage)
    assert storage.load_chapter(0).segments[0].target is None
    assert storage.read_artifact(f"{result.precision_key}/publication.json")["status"] == "ready"
    TranslationService.save_precision_batch(storage, plan, result)
    executor.mark_published(storage, result)
    saved = storage.load_chapter(0).segments[0]
    assert saved.target == "确认的自然译文"
    assert saved.anchor == "a"
    assert saved.meta == {"style": {"bold": True}}
    assert saved.resource_href == "chapter.xhtml"
    assert executor.execute(plan, storage) == result
    assert len(client.calls) == 4
    assert all(call["max_tokens"] is None for call in client.calls)
    if isinstance(storage, PostgresStorage):
        assert not Path(storage.run_dir, "precision").exists()


def test_initialization_marker_and_complete_metadata_round_trip(storage, tmp_path):
    doc = document(tmp_path)
    digest = source_sha256(doc.source_path)
    assert not storage.exists()
    storage.begin_initialization(digest)
    manifest = storage.stage_document(doc, source_hash=digest)
    assert not storage.exists(), "Staged chapters must not mark interrupted preparation complete"
    manifest["custom_checkpoint"] = {"phase": 2}
    manifest["chapters"][0]["custom_field"] = "retain"
    storage.save_manifest(manifest)
    storage.finish_initialization()
    assert storage.exists()
    loaded = storage.load_manifest()
    assert loaded["custom_checkpoint"] == {"phase": 2}
    assert loaded["chapters"][0]["toc_entry_id"] == "toc-a"
    assert loaded["chapters"][0]["custom_field"] == "retain"
    assert loaded["meta"] == {"format_metadata": {"nested": [1, 2]}}
    assert storage.load_chapter(0).model_dump() == doc.chapters[0].model_dump()
    assert storage.load_annotation_contexts() == {"note": {"source": "Original note"}}
    assert storage.ensure_source_identity(doc.source_path) == digest
    with pytest.raises(ValueError):
        storage.ensure_source_identity(doc.source_path, actual_sha256="0" * 64)


def test_atomic_chapter_and_export_snapshot(storage, tmp_path):
    doc, digest = initialize(storage, tmp_path)
    before = storage.create_export_snapshot(actual_sha256=digest)
    changed = doc.chapters[0].model_copy(deep=True)
    changed.segments[0].target = "新译文"
    storage.save_chapter_with_status(changed, "done")
    after = storage.create_export_snapshot(actual_sha256=digest)
    assert before.load_chapter(0).segments[0].target == "润色译文"
    assert before.load_manifest()["chapters"][0]["status"] == "pending"
    assert after.load_chapter(0).segments[0].target == "新译文"
    assert after.load_manifest()["chapters"][0]["status"] == "done"
    copy = after.load_chapter(0)
    copy.segments[0].target = "corrupted copy"
    assert after.load_chapter(0).segments[0].target == "新译文"


def test_glossary_order_conflict_and_batch_checkpoint(storage, tmp_path):
    initialize(storage, tmp_path)
    storage.upsert_term(GlossaryTerm(source="Zed", target="泽德"))
    storage.upsert_term(GlossaryTerm(source="Amy", target="艾米"))
    assert [term.source for term in storage.all_terms()] == ["Zed", "Amy"]
    assert storage.upsert_term(GlossaryTerm(source="Zed", target="另一译名")) == "conflict"
    assert storage.get_term("Zed").target == "泽德"
    assert storage.resolve_term("Zed", "确认译名")
    storage.mark_conflicts_resolved("Zed")
    assert storage.open_conflicts() == []
    assert [term.source for term in storage.all_terms()] == ["Zed", "Amy"]
    storage.log_event("batch_glossary_extracted", chapter=0, start_index=2, count=4)
    storage.log_event("batch_glossary_extracted", chapter=1, start_index=0, count=2)
    assert storage.completed_batch_glossary_keys(0) == {"2:4"}


def test_checkpoint_query_scopes_by_project_and_numeric_chapter(pg_storage, pg_pool, monkeypatch):
    event = "batch_glossary_extracted"
    for chapter, start in [(1, 1), (1.0, 2), (True, 3), ("1", 4), (2, 5), (1, "6")]:
        pg_storage.log_event(event, chapter=chapter, start_index=start, count=1)
    pg_storage.log_event(event, chapter=1, start_index=1, count=1)
    pg_storage.log_event(event, chapter=1, count=1)
    pg_storage.log_event("unrelated", chapter=1, start_index=8, count=1)
    other = uuid.uuid4().hex
    with pg_pool.connection() as conn:
        conn.execute("INSERT INTO projects(id,name) VALUES(%s,'other')", (other,))
    PostgresStorage(other, pg_pool).log_event(event, chapter=1, start_index=9, count=1)
    monkeypatch.setattr(pg_storage, "list_events", lambda **kw: pytest.fail("read full ledger"))
    assert pg_storage.completed_batch_glossary_keys(1) == {"1:1", "2:1", "3:1"}
    assert pg_storage.completed_batch_glossary_keys(3) == set()


def test_glossary_display_pages_do_not_reorder_prompt_terms(storage):
    sources = ["𐀀", "中", "a", "Z", "\ue000", "Å"]
    for source in sources:
        storage.upsert_term(
            GlossaryTerm(source=source, target="Straße", aliases=["Alias"], type="person")
        )
    for query in ("", "STRASSE", "alias"):
        items, total = storage.list_terms_page(q=query, offset=1, limit=2, term_type="person")
        assert total == len(sources)
        assert [term.source for term in items] == sorted(sources)[1:3]
    assert storage.list_terms_page(offset=100) == ([], len(sources))
    assert storage.list_terms_page(term_type="term") == ([], 0)
    assert storage.list_terms_page(q="not present") == ([], 0)
    assert {term.source for term in storage.get_terms(["Z", "a", "absent"])} == {"Z", "a"}
    assert [term.source for term in storage.all_terms()] == sources


def test_repeated_extraction_keeps_alias_order_and_appends_new_aliases(storage):
    storage.upsert_term(GlossaryTerm("蓮", "莲", aliases=["蓮くん", "レン", "蓮くん"]))
    assert storage.upsert_term(GlossaryTerm("蓮", "莲", aliases=["レン", "蓮くん"])) == "unchanged"
    assert storage.all_terms()[0].aliases == ["蓮くん", "レン"]
    storage.upsert_term(GlossaryTerm("蓮", "莲", aliases=["れんれん", "レン"]))
    assert storage.all_terms()[0].aliases == ["蓮くん", "レン", "れんれん"]


def test_review_artifacts_and_timing_are_durable_and_idempotent(storage, tmp_path):
    initialize(storage, tmp_path)
    key = "reviews/review-2026/result.json"
    result = {"status": "interrupted", "issues": [{"chapter": 0, "index": 0}]}
    storage.write_artifact(key, result)
    storage.write_artifact("reviews/review-2026/checkpoint.json", {"round": 2})
    storage.append_artifact_record("reviews/review-2026/events.jsonl", {"seq": 1, "event": "start"})
    storage.append_artifact_record("reviews/review-2026/events.jsonl", {"seq": 2, "event": "pause"})
    assert storage.load_latest_review_result() == result
    assert len(storage.read_artifact_records("reviews/review-2026/events.jsonl")) == 2
    assert key in storage.list_artifacts("reviews/")
    record = {"id": "run-a", "elapsed_seconds": 3, "status": "completed"}
    storage.record_timing(record)
    ledger = storage.record_timing(record)
    assert ledger["total_seconds"] == 3
    assert len(ledger["runs"]) == 1


def test_usage_commit_recovery_does_not_double_charge(storage, tmp_path):
    initialize(storage, tmp_path)
    ledger = empty_usage()
    key = "reviews/review-2026/usage.json"
    storage.prepare_usage_commit({"usage.json": ledger, key: ledger})
    storage.recover_usage()
    storage.recover_usage()
    assert storage.load_usage() == ledger
    assert storage.read_artifact(key) == ledger
    assert storage.read_artifact("usage-pending.json") is None


@pytest.mark.parametrize("failure", ["commit", "recover", "event"])
def test_usage_coordinator_retries_postgres_failures_without_losing_calls(
    pg_storage, monkeypatch, failure
):
    tracker = UsageTracker()

    class Source:
        def usage_summary(self) -> dict:
            return tracker.summary()

    coordinator = UsageCoordinator(Source())
    tracker.record("fast", UsageSample(10, 5, 15))
    recover = pg_storage.recover_usage
    state_lock = pg_storage.state_lock
    recoveries = 0

    def fail_publication():
        nonlocal recoveries
        recoveries += 1
        if recoveries == 2:
            raise OSError("interrupted")
        recover()

    def fail_event(*args, **kwargs):
        raise OSError("interrupted")

    @contextmanager
    def fail_commit():
        outer = getattr(pg_storage._local, "state_conn", None) is None
        with state_lock():
            yield
            if outer:
                raise OSError("interrupted")

    with monkeypatch.context() as patch:
        method, replacement = {
            "commit": ("state_lock", fail_commit),
            "recover": ("recover_usage", fail_publication),
            "event": ("log_event", fail_event),
        }[failure]
        patch.setattr(pg_storage, method, replacement)
        with pytest.raises(OSError, match="interrupted"):
            coordinator.flush(pg_storage, scope="test")
    assert (pg_storage.read_artifact("usage-pending.json") is not None) == (failure != "commit")
    tracker.record("fast", UsageSample(10, 5, 15))
    assert coordinator.flush(pg_storage, scope="retry")["totals"]["calls"] == 2
    assert coordinator.flush(pg_storage, scope="retry")["totals"]["calls"] == 2


@pytest.mark.parametrize("published", [False, True])
def test_initialization_retry_preserves_preparation_and_recovers_usage(pg_storage, published):
    tracker = UsageTracker()
    tracker.record("fast", UsageSample(10, 5, 15), stage="analysis")
    ledger = tracker.summary()
    key = "preparation/analysis/source-bound.json"
    pg_storage.begin_initialization("a" * 64)
    pg_storage.write_artifact(key, {"style": "restrained"})
    pg_storage.prepare_usage_commit({"usage.json": ledger})
    if published:
        pg_storage.save_usage(ledger)
    for _ in range(2):
        pg_storage.begin_initialization("a" * 64)
        assert pg_storage.load_usage() == ledger
        assert pg_storage.read_artifact("usage-pending.json") is None
        assert pg_storage.read_artifact(key) == {"style": "restrained"}
    pg_storage.begin_initialization("b" * 64)
    assert pg_storage.load_usage() is None
    assert pg_storage.read_artifact(key) is None


def test_postgres_initialization_rollback_and_project_isolation(pg_storage, pg_pool, tmp_path):
    doc = document(tmp_path)
    digest = source_sha256(doc.source_path)
    pg_storage.begin_initialization(digest)
    pg_storage.stage_document(doc, source_hash=digest)
    pg_storage.upsert_term(GlossaryTerm(source="stale", target="旧"))
    pg_storage.begin_initialization(digest)
    assert not pg_storage.exists()
    assert pg_storage.all_terms() == []
    assert pg_storage.load_manifest()["chapters"] == []
    other_pid = uuid.uuid4().hex
    with pg_pool.connection() as conn:
        conn.execute("INSERT INTO projects(id,name) VALUES(%s,'other')", (other_pid,))
    other = PostgresStorage(other_pid, pg_pool, run_dir=str(tmp_path / "other"))
    pg_storage.write_artifact("reviews/review-a/result.json", {"status": "done"})
    assert other.list_artifacts() == []
    assert not Path(pg_storage.run_dir).exists(), (
        "DB writes must not create a shadow state directory"
    )


def test_postgres_lock_is_session_scoped_and_nonblocking(pg_storage, pg_pool):
    other = PostgresStorage(pg_storage.project_id, pg_pool)
    with pg_storage.lock():
        with pg_storage.lock():  # Same-thread nested workflow calls are reentrant.
            with pytest.raises(ProjectBusyError):
                with other.lock(blocking=False):
                    pytest.fail("Concurrent writer entered the project")
        with pg_pool.connection() as conn:
            rows = conn.execute(
                """SELECT a.xact_start FROM pg_stat_activity a JOIN pg_locks l
                ON a.pid=l.pid WHERE l.locktype='advisory' AND l.objid=(%s::bigint & 4294967295)::oid
                AND l.granted""",
                (pg_storage._lock_key("write"),),
            ).fetchall()
        assert rows and all(row[0] is None for row in rows), "LLM wait must not hold a transaction"
    with other.lock(blocking=False):
        pass


def test_postgres_export_is_one_snapshot_during_concurrent_publish(
    pg_storage, pg_pool, tmp_path, monkeypatch
):
    doc, digest = initialize(pg_storage, tmp_path)
    writer = PostgresStorage(pg_storage.project_id, pg_pool)
    ready = threading.Event()
    published = threading.Event()
    errors = []
    original = pg_storage.load_chapter

    def delayed_load(ci):
        ready.set()
        assert published.wait(5), "Writer should commit without blocking on export rendering"
        return original(ci)

    def publish():
        try:
            assert ready.wait(5)
            chapter = doc.chapters[0].model_copy(deep=True)
            chapter.segments[0].target = "concurrent translation"
            writer.save_chapter_with_status(chapter, "done")
        except BaseException as error:
            errors.append(error)
        finally:
            published.set()

    monkeypatch.setattr(pg_storage, "load_chapter", delayed_load)
    thread = threading.Thread(target=publish)
    thread.start()
    snapshot = pg_storage.create_export_snapshot(actual_sha256=digest)
    thread.join(5)
    assert not errors
    assert snapshot.load_manifest()["chapters"][0]["status"] == "pending"
    assert snapshot.load_chapter(0).segments[0].target == "润色译文"
    assert writer.load_chapter(0).segments[0].target == "concurrent translation"


def test_postgres_state_transaction_rolls_back_complete_chapter(pg_storage, tmp_path):
    doc, _ = initialize(pg_storage, tmp_path)
    changed = doc.chapters[0].model_copy(deep=True)
    changed.segments[0].target = "should roll back"
    with pytest.raises(RuntimeError):
        with pg_storage.state_lock():
            pg_storage.save_chapter_with_status(changed, "done")
            raise RuntimeError("injected publication failure")
    assert pg_storage.load_chapter(0).segments[0].target == "润色译文"
    assert pg_storage.load_manifest()["chapters"][0]["status"] == "pending"


def test_postgres_nested_state_lock_failure_rolls_back_to_savepoint(pg_storage, tmp_path):
    initialize(pg_storage, tmp_path)
    before = pg_storage.load_manifest()["title"]
    with pg_storage.state_lock():
        manifest = pg_storage.load_manifest()
        manifest["title"] = "outer-rename"
        pg_storage.save_manifest(manifest)
        with pytest.raises(DivisionByZero):
            with pg_storage.state_lock():
                nested = pg_storage.load_manifest()
                nested["title"] = "nested-rename"
                pg_storage.save_manifest(nested)
                with pg_storage._conn as conn:
                    conn.execute("SELECT 1/0")
        # The savepoint rollback leaves the connection usable for more state writes.
        final = pg_storage.load_manifest()
        final["title"] = "final-rename"
        pg_storage.save_manifest(final)
    assert pg_storage.load_manifest()["title"] == "final-rename"
    assert before != "final-rename"


def test_postgres_nested_state_lock_failure_propagating_rolls_back_everything(pg_storage, tmp_path):
    initialize(pg_storage, tmp_path)
    before = pg_storage.load_manifest()["title"]
    with pytest.raises(DivisionByZero):
        with pg_storage.state_lock():
            manifest = pg_storage.load_manifest()
            manifest["title"] = "never-committed"
            pg_storage.save_manifest(manifest)
            with pg_storage.state_lock():
                with pg_storage._conn as conn:
                    conn.execute("SELECT 1/0")
    assert pg_storage.load_manifest()["title"] == before


def test_postgres_complete_workflow_review_reuse_and_export(pg_storage, tmp_path):
    from tests.fake_llm import MeteredFakeClient, routing_handler
    from wenyi_core.config import Config
    from wenyi_core.pipeline.orchestrator import Orchestrator

    doc = document(tmp_path)
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {
                "book_understanding": True,
                "polish": True,
                "review": True,
                "review_autofix": True,
            },
            "paths": {"state_dir": str(tmp_path / "unused-cli-state")},
        }
    )
    client = MeteredFakeClient(handler=routing_handler)
    orch = Orchestrator(config, client=client, storage=pg_storage)
    prepared = orch.prepare_for_translation(doc.source_path)
    assert prepared is pg_storage and prepared.exists()
    translated = orch.run(doc.source_path)
    assert translated is pg_storage
    assert pg_storage.pending_chapters() == []
    assert any(
        segment.target_before_polish
        for entry in pg_storage.load_manifest()["chapters"]
        for segment in pg_storage.load_chapter(entry["index"]).segments
    )
    first = orch.run_review(doc.source_path)
    reviewer_calls = len([call for call in client.calls if call["operation"].startswith("review.")])
    second = orch.run_review(doc.source_path)
    assert second["review_dir"] == first["review_dir"]
    assert (
        len([call for call in client.calls if call["operation"].startswith("review.")])
        == reviewer_calls
    )
    assert pg_storage.load_latest_review_result()["status"] == "completed"
    assert pg_storage.load_usage()["totals"]["calls"] > 0
    outcome = orch.run_steps(
        doc.source_path,
        {"assemble"},
        out_format="txt",
        out_path=str(tmp_path / "translated.txt"),
    )
    assert "report" not in outcome
    assert all(Path(path).is_file() for path in outcome["outputs"])
    assert pg_storage.read_artifact("timing.json")["total_seconds"] > 0
    assert not list((tmp_path / "resources").rglob("*.json"))
    assert not list((tmp_path / "resources").rglob("*.db"))


def test_postgres_review_interrupt_restores_same_run(pg_storage, tmp_path, monkeypatch):
    from tests.fake_llm import MeteredFakeClient, routing_handler
    from wenyi_core.config import Config
    from wenyi_core.pipeline.orchestrator import Orchestrator

    doc = document(tmp_path)
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {"review_autofix": False},
        }
    )
    first = Orchestrator(
        config, client=MeteredFakeClient(handler=routing_handler), storage=pg_storage
    )
    first.run(doc.source_path)
    with monkeypatch.context() as patcher:
        patcher.setattr(
            first._review._chunks,
            "review_chapter",
            lambda *_a, **_kw: (_ for _ in ()).throw(KeyboardInterrupt("pause")),
        )
        with pytest.raises(KeyboardInterrupt):
            first.run_review(doc.source_path)
    interrupted = pg_storage.load_latest_review_result()
    assert interrupted["status"] == "interrupted"
    second = Orchestrator(
        config, client=MeteredFakeClient(handler=routing_handler), storage=pg_storage
    )
    result = second.run_review(doc.source_path)
    assert result["review_result"]["review_id"] == interrupted["review_id"]
    assert result["review_result"]["status"] == "completed"
    usage = pg_storage.load_usage()
    second.run_review(doc.source_path)
    assert pg_storage.load_usage() == usage


@pytest.mark.parametrize("external_edit", [False, True])
def test_postgres_autofix_publication_resume_protects_manual_edit(
    pg_storage, tmp_path, monkeypatch, external_edit
):
    from wenyi_core.config import Config
    from wenyi_core.llm.providers.fake import FakeClient
    from wenyi_core.pipeline.orchestrator import Orchestrator
    from wenyi_core.review.models import ReviewOutcome
    from wenyi_core.review.run_store import ReviewRunStore

    initialize(pg_storage, tmp_path)
    debug = ReviewRunStore(pg_storage.run_dir, storage=pg_storage)
    debug.start(
        reviewed_content_digest="baseline", metadata={"config": {}, "glossary_fingerprint": "g"}
    )
    changes = [{"chapter": 0, "index": 0, "suggested_target": "发布修订译文"}]
    result = debug.finish(
        status="completed",
        termination="clean_confirmed",
        summary={"issue_count": 0, "change_count": 1, "review_round_count": 1},
        issues=[],
        changes=changes,
    )
    outcome = ReviewOutcome(run_dir=debug.run_dir, result=result, usage={})
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {"review_autofix": True},
        }
    )
    original = ReviewRunStore.write_json

    def stop_after_index(self, name, data):
        original(self, name, data)
        if name == "autofix/index.json":
            raise KeyboardInterrupt("publication index persisted")

    with monkeypatch.context() as patcher:
        patcher.setattr(ReviewRunStore, "write_json", stop_after_index)
        with pytest.raises(KeyboardInterrupt):
            Orchestrator(config, client=FakeClient(), storage=pg_storage)._review_autofix.run(
                pg_storage, outcome, []
            )
    if external_edit:
        chapter = pg_storage.load_chapter(0)
        chapter.segments[0].target = "人工修改"
        pg_storage.save_chapter(chapter)
    client = FakeClient()
    resumed = Orchestrator(config, client=client, storage=pg_storage)._review_autofix
    result = resumed.resume_pending(pg_storage)
    assert result is not None
    assert pg_storage.load_chapter(0).segments[0].target == (
        "人工修改" if external_edit else "发布修订译文"
    )
    assert result.result["autofix"]["status"] == ("partial" if external_edit else "completed")
    assert resumed.resume_pending(pg_storage) is None
    assert client.calls == []
    assert not list((tmp_path / "resources").rglob("*.json"))


def test_postgres_dal_config_job_identity_errors_and_review_summary(
    pg_storage, pg_pool, tmp_path, monkeypatch
):
    from wenyi_api import dal

    monkeypatch.setattr(dal, "get_pool", lambda: pg_pool)
    pid = pg_storage.project_id
    doc, digest = initialize(pg_storage, tmp_path)
    config = {"pipeline": {"review_autofix": False}}
    dal.set_project_config(pid, config)
    dal.set_project_source(
        pid, doc.source_path, "中文书名", source_sha256=digest, source_meta={"parsed": True}
    )
    project = must(dal.get_project(pid))
    assert project["config"] == config
    assert project["initialized"] and project["source_sha256"] == digest
    assert project["source_meta"] == {"parsed": True}
    dal.set_project_status(pid, "error", error="Service failed")
    assert must(dal.get_project(pid))["error"] == "Service failed"
    dal.set_project_status(pid, "reviewing")
    assert must(dal.get_project(pid))["error"] is None
    job_id = dal.create_job(
        pid, "review", "queue-1", params={"chapter": 0}, config_snapshot=config, run_id="run-1"
    )
    assert must(dal.get_job_by_arq_id("queue-1"))["id"] == job_id
    assert must(dal.get_job(job_id))["params"]["config_snapshot"] == config
    dal.set_job_status(job_id, "paused")
    assert must(dal.latest_resumable_job(pid))["run_id"] == "run-1"
    later = dal.create_job(pid, "review", "queue-2", run_id="run-2")
    dal.set_job_status(later, "done")
    assert dal.latest_resumable_job(pid) is None
    # Summaries carry counts only; review findings are read with the chapter.
    assert set(dal.chapter_summaries(pid)[0]) == {
        "index",
        "title",
        "title_translated",
        "status",
        "word_count",
        "target_word_count",
    }


def test_postgres_initialization_preserves_only_matching_preview(pg_storage, pg_pool, tmp_path):
    doc = document(tmp_path)
    digest = source_sha256(doc.source_path)
    with pg_pool.connection() as conn:
        conn.execute(
            "UPDATE projects SET source_sha256=%s WHERE id=%s", (digest, pg_storage.project_id)
        )
    pg_storage.write_artifact(
        "parsed_document.json", {"source_sha256": digest, "document": doc.model_dump()}
    )
    pg_storage.write_artifact("preview.json", {"title": "Book"})
    pg_storage.write_artifact("reviews/review-obsolete/result.json", {"status": "failed"})
    pg_storage.begin_initialization(digest)
    assert pg_storage.read_artifact("parsed_document.json")["source_sha256"] == digest
    assert pg_storage.read_artifact("preview.json") == {"title": "Book"}
    assert set(pg_storage.list_artifacts()) == {"parsed_document.json", "preview.json"}
    assert pg_storage.read_artifact("reviews/review-obsolete/result.json") is None


def test_locks_do_not_starve_shared_pool_connections(pg_pool, tmp_path):
    """Nine concurrent project locks must leave the shared pool fully usable."""
    holders = []
    with ExitStack() as held:
        for index in range(9):  # One more holder than the fixture pool's max_size.
            pid = uuid.uuid4().hex
            with pg_pool.connection() as conn:
                conn.execute("INSERT INTO projects(id,name) VALUES(%s,'lock-load')", (pid,))
            storage = PostgresStorage(pid, pg_pool, run_dir=str(tmp_path / f"hold-{index}"))
            holders.append(storage)
            held.enter_context(storage.lock())
        # Every lock above sits on its own dedicated connection, so the shared
        # pool still serves state reads and accepts new checkouts instantly.
        with pg_pool.connection(timeout=2) as conn:
            assert conn.execute("SELECT 1").fetchone() == (1,)
        # exists() reports a committed manifest, not merely a catalog row.
        assert not holders[0].exists()
        extra = PostgresStorage(uuid.uuid4().hex, pg_pool, run_dir=str(tmp_path / "extra"))
        with extra.lock(blocking=False):
            pass


def test_segment_writes_touch_only_real_changes_and_handle_removed_keys(pg_storage, monkeypatch):
    monkeypatch.setattr(pg_storage, "_SEGMENT_BATCH_SIZE", 2)
    chapter = Chapter(
        index=4,
        segments=[Segment(index=i, source=f"Text {i}") for i in (1, 4, 7, 9, 11)],
    )
    other = Chapter(index=3, segments=[Segment(index=4, source="Other", target="")])
    pg_storage.save_chapters([chapter, other])

    with pg_storage.state_lock(), pg_storage._conn as conn:

        def writes():
            return conn.execute(
                """SELECT n_tup_ins,n_tup_upd,n_tup_del FROM pg_stat_xact_user_tables
                   WHERE relid='segments'::regclass"""
            ).fetchone()

        # Compare deltas: a pooled backend may still have unflushed counters.
        inserted, updated, deleted = writes()
        chapter.meta["review_invalidated_at"] = "now"
        pg_storage.save_chapter(chapter)
        assert writes() == (inserted, updated, deleted)
        chapter.segments[2].target = ""
        pg_storage.save_chapter(chapter, revision_kind="manual")
        assert writes() == (inserted, updated + 1, deleted)
        pg_storage.save_chapter(chapter)
        assert writes() == (inserted, updated + 1, deleted)
    assert pg_storage.load_segment_history(4, 7)[0]["kind"] == "manual"
    chapter.segments[0].meta = {"style": {"bold": True}}
    chapter.segments[1].target_before_polish = "first"
    chapter.segments[2].target = None
    chapter.segments[3].anchor = "p"
    chapter.segments[3].cont = True
    chapter.segments[3].resource_href = "body.xhtml"
    chapter.segments.pop()
    chapter.segments.append(Segment(index=20, source="New", kind="heading"))
    pg_storage.save_chapter(chapter)
    assert pg_storage.load_chapter(4) == chapter
    assert pg_storage.load_segment_history(4, 1) == []
    assert pg_storage.load_segment_history(4, 7)[0]["before"] == ""
    pg_storage.save_chapter(Chapter(index=4))
    assert pg_storage.load_chapter(4).segments == []
    assert pg_storage.load_chapter(3) == other


def test_invalid_later_chunk_rolls_back_segments_and_revisions(pg_storage, monkeypatch):
    monkeypatch.setattr(pg_storage, "_CHAPTER_BATCH_SIZE", 1)
    first = Chapter(index=1, segments=[Segment(index=0, source="Original")])
    pg_storage.save_chapter(first)
    changed = first.model_copy(deep=True)
    changed.segments[0].target = "Changed"
    duplicate = Chapter(index=2, segments=[Segment(index=1, source="Same key")] * 2)
    with pytest.raises(ValueError, match="Duplicate segment"):
        pg_storage.save_chapters([changed, duplicate])
    assert pg_storage.load_chapter(1) == first
    assert pg_storage.load_segment_history(1, 0) == []
    with pytest.raises(KeyError):
        pg_storage.load_chapter(2)


def test_save_chapters_batches_chapter_writes(pg_storage, tmp_path, monkeypatch):
    monkeypatch.setattr(PostgresStorage, "_CHAPTER_BATCH_SIZE", 2)
    source = tmp_path / "batch-source.txt"
    source.write_text("batch source", encoding="utf-8")
    chapters = [
        Chapter(
            index=index,
            title=f"Chapter {index}",
            href=f"chapter-{index}.xhtml",
            segments=[
                Segment(index=0, source=f"Source {index}", anchor="a"),
                Segment(index=1, source=f"Second {index}", target=f"Target {index}"),
            ],
        )
        for index in range(5)
    ]
    doc = Document(
        title="Batch",
        fmt="text",
        source_lang="en",
        target_lang="zh",
        source_path=str(source),
        meta={},
        chapters=chapters,
    )
    digest = source_sha256(doc.source_path)

    pg_storage.begin_initialization(digest)
    manifest = pg_storage.stage_document(doc, source_hash=digest)
    pg_storage.save_manifest(manifest)
    pg_storage.finish_initialization()

    for chapter in chapters:
        # PostgreSQL keeps chapters in relational tables; the chapter artifact key
        # belongs to the file and SQLite backends.
        assert pg_storage.read_artifact(f"chapters/ch{chapter.index}.json") is None
        assert pg_storage.load_chapter(chapter.index).title == chapter.title

    def revision_count() -> int:
        # The module-scoped schema is shared by every test here; count only this project.
        with pg_storage._conn as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM segment_revisions WHERE project_id=%s",
                (pg_storage.project_id,),
            ).fetchone()[0]

    initial = revision_count()
    assert initial == 5
    pg_storage.save_chapters(chapters)
    assert revision_count() == initial

"""Regression checks for worker cancellation and stale delivery state races."""

from __future__ import annotations

import asyncio
import os
from contextvars import copy_context
from dataclasses import replace

import pytest
from api_test_support import initialize
from type_helpers import must
from wenyi_api import dal
from wenyi_api.adapters import postgres_repository
from wenyi_api.telemetry import RedisTelemetry
from wenyi_backend.context import current_context, use_context
from wenyi_backend.execution import bindings, exporting, operations, runner
from wenyi_backend.execution.contracts import ExecutionRequest, ExportRequest
from wenyi_backend.workers import tasks
from wenyi_core.config import Config
from wenyi_core.llm.limits import RequestLimits, RequestStopped
from wenyi_core.llm.providers.fake import FakeClient


@pytest.fixture
def worker_state(pg_storage, pg_pool, monkeypatch):
    from wenyi_core.llm import factory

    monkeypatch.setattr(dal, "get_pool", lambda: pg_pool)
    monkeypatch.setattr(runner, "redis_progress_fn", lambda *_a, **_k: lambda *_: None)
    config = Config.from_dict(
        {"language": {"source": "en", "target": "zh"}, "llm": {"preset": "fake"}}
    )
    monkeypatch.setattr(bindings, "build_config_for", lambda *_: config)
    monkeypatch.setattr(factory, "build_client", lambda _: FakeClient())
    context = replace(
        current_context(),
        storage_for=lambda _: pg_storage,
        build_client=lambda cfg: factory.build_client(cfg),
    )
    postgres_repository(context)._pool = pg_pool
    telemetry = context.telemetry
    assert isinstance(telemetry, RedisTelemetry)
    telemetry.url = os.environ.get("WENYI_TEST_REDIS_URL", "redis://127.0.0.1:56379/0")
    with use_context(context):
        yield pg_storage


def execute_workflow(kind, pid, run_id, params=None):
    asyncio.run(
        runner.run(
            ExecutionRequest(kind, pid, run_id, params or {}),
            bindings.workflow_dependencies(current_context()),
        )
    )


def test_cancelled_requests_pause_without_recording_an_error(worker_state, monkeypatch):
    pid = worker_state.project_id
    job_id = dal.create_job(pid, "translation", "cancelled-run", run_id="cancelled-run")
    dal.set_project_status(pid, "translating")

    def cancelled(*_):
        limits = RequestLimits(Config.from_dict({"llm": {"preset": "fake"}}).llm)
        limits.cancel()
        limits.check()

    monkeypatch.setattr(operations, "book_operation", cancelled)
    execute_workflow("translation", pid, "cancelled-run")
    assert must(dal.get_project(pid))["status"] == "paused"
    assert must(dal.get_project(pid))["error"] is None
    assert must(dal.get_job(job_id))["status"] == "paused"
    assert must(dal.get_job(job_id))["error"] is None
    events = worker_state.list_events()
    pause = next(event for event in events if event["event"] == "task_paused")
    assert pause["kind"] == "translation"
    assert pause["run_id"] == "cancelled-run"
    assert "reason" not in pause
    assert not any(event["event"] == "pipeline_error" for event in events)


@pytest.mark.parametrize(
    "reason",
    [
        "Model request budget exhausted",
        "Model request deadline reached; resume with a new deadline",
    ],
)
def test_limit_stops_keep_actionable_diagnostics(worker_state, monkeypatch, reason):
    pid = worker_state.project_id
    job_id = dal.create_job(pid, "translation", "budget-run", run_id="budget-run")
    dal.set_project_status(pid, "translating")

    def exhausted(*_):
        raise RequestStopped(reason)

    monkeypatch.setattr(operations, "book_operation", exhausted)
    execute_workflow("translation", pid, "budget-run")
    assert must(dal.get_project(pid))["status"] == "paused"
    assert must(dal.get_project(pid))["error"] == reason
    assert must(dal.get_job(job_id))["error"] == reason
    pause = next(event for event in worker_state.list_events() if event["event"] == "task_paused")
    assert pause["reason"] == reason


def test_superseded_redis_delivery_cannot_execute_over_new_work(worker_state, monkeypatch):
    pid = worker_state.project_id
    old = dal.create_job(pid, "translation", "old-delivery", run_id="old-delivery")
    dal.set_job_status(old, "interrupted")
    new = dal.create_job(pid, "translation", "new-delivery", run_id="new-delivery")
    dal.set_project_status(pid, "translating")
    calls = []

    def operation(*_):
        calls.append("unexpected old workflow")
        return "done"

    monkeypatch.setattr(operations, "book_operation", operation)
    execute_workflow("translation", pid, "old-delivery")
    assert calls == []
    assert must(dal.get_job(new))["status"] == "queued"
    assert must(dal.get_project(pid))["status"] == "translating"


def test_async_error_fallback_does_not_overwrite_a_newer_task(worker_state, monkeypatch):
    pid = worker_state.project_id
    old = dal.create_job(pid, "translation", "old-failure", run_id="old-failure")
    dal.set_project_status(pid, "translating")
    latest = []

    def failed_thread(*_):
        # The thread has persisted its failure and released the project lock.
        dal.set_job_status(old, "error", error="old service failure")
        dal.set_project_status(pid, "error", error="old service failure")
        # A user retry can now acquire the project before the Future exception
        # reaches _run's fallback handler on the event loop.
        latest.append(dal.create_job(pid, "translation", "new-retry", run_id="new-retry"))
        dal.set_project_status(pid, "translating")
        raise RuntimeError("old service failure")

    monkeypatch.setattr(runner, "execute", failed_thread)
    with pytest.raises(RuntimeError, match="old service failure"):
        asyncio.run(tasks._run("translation", pid, "old-failure", {}))
    assert must(dal.get_job(latest[0]))["status"] == "queued"
    assert must(dal.get_project(pid))["status"] == "translating"


def test_worker_streams_time_and_usage_before_a_batch_finishes(worker_state, monkeypatch):
    import time

    from redis import Redis
    from wenyi_backend.routers import configuration
    from wenyi_core.llm.usage import UsageSample
    from wenyi_core.pipeline.run.runtime import PipelineRuntime
    from wenyi_core.timing import RunTimer

    redis_url = os.environ.get("WENYI_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set WENYI_TEST_REDIS_URL for live worker statistics")
    pid = worker_state.project_id
    monkeypatch.setattr(current_context().telemetry, "url", redis_url)
    monkeypatch.setattr(configuration, "storage_for", lambda _: worker_state)
    paused = True

    def operation(request, store, config, client, progress, services):
        runtime = PipelineRuntime(config, client)
        baseline = (store.load_usage() or {"totals": {"total_tokens": 0}})["totals"]["total_tokens"]
        previous_seconds = (store.read_artifact("timing.json") or {}).get("total_seconds", 0)
        with RunTimer("workflow") as timer:
            timer.store = store
            try:
                client.usage.record("fast", UsageSample(4, 6, 10), "translation.body")
                # No progress callback or chapter save occurs while the model batch is active.
                deadline = time.monotonic() + 5
                while True:
                    stats = configuration.project_stats(pid)
                    if (
                        stats.get("usage", {}).get("totals", {}).get("total_tokens")
                        == baseline + 10
                    ):
                        break
                    assert time.monotonic() < deadline, "Worker heartbeat did not publish usage"
                    time.sleep(0.02)
                assert stats["live"]["run_id"] == ("first-run" if paused else "resumed-run")
                assert stats["timing"]["total_seconds"] > previous_seconds
                assert stats["timing"]["runs"][-1]["status"] == "running"
                assert (store.load_usage() or {"totals": {"total_tokens": 0}})["totals"][
                    "total_tokens"
                ] == baseline
                if paused:
                    raise runner.PauseRequested(pid)
            finally:
                runtime.usage.flush(store, scope="test")
        return "done"

    monkeypatch.setattr(operations, "book_operation", operation)
    with Redis.from_url(redis_url) as redis:
        try:
            for run_id, expected_status, tokens in [
                ("first-run", "paused", 10),
                ("resumed-run", "done", 20),
            ]:
                dal.create_job(pid, "translation", run_id, run_id=run_id)
                dal.set_project_status(pid, "translating")
                execute_workflow("translation", pid, run_id)
                assert must(dal.get_project(pid))["status"] == expected_status
                final = configuration.project_stats(pid)
                assert "live" not in final
                assert final["usage"]["totals"]["total_tokens"] == tokens
                assert len(final["timing"]["runs"]) == tokens // 10
                assert all(row["status"] != "running" for row in final["timing"]["runs"])
                paused = False
        finally:
            redis.delete(f"project:{pid}:stats")


def _aged_export(storage, pool, run_id, status="running"):
    export_id = dal.create_export(storage.project_id, "txt", {})
    job_id = dal.create_job(
        storage.project_id,
        "export",
        run_id,
        run_id=run_id,
        params={"export_id": export_id},
        status=status,
    )
    with pool.connection() as conn:
        conn.execute("UPDATE jobs SET updated_at=now()-interval '3 minutes' WHERE id=%s", (job_id,))
    return export_id, job_id


def _export_row(pool, export_id):
    with pool.connection() as conn:
        return conn.execute("SELECT status,error FROM exports WHERE id=%s", (export_id,)).fetchone()


@pytest.fixture
def recovery_state(worker_state, pg_pool, monkeypatch):
    from dataclasses import replace

    from wenyi_api.storage_pg import PostgresStorage
    from wenyi_api.workers import recovery
    from wenyi_backend.context import current_context, use_context

    monkeypatch.setattr(recovery, "get_pool", lambda: pg_pool)
    context = replace(
        current_context(),
        storage_for=lambda pid: PostgresStorage(pid, pg_pool, run_dir=worker_state.run_dir),
    )
    with use_context(context):
        yield worker_state, recovery


def test_export_recovery_marks_orphan_error_without_changing_project(recovery_state, pg_pool):
    storage, recovery = recovery_state
    dal.set_project_status(storage.project_id, "translating")
    export_id, job_id = _aged_export(storage, pg_pool, "orphan-render")
    asyncio.run(recovery.recover_jobs({"redis": None}))
    assert must(dal.get_job(job_id))["status"] == "error"
    assert _export_row(pg_pool, export_id)[0] == "error"
    assert must(dal.get_project(storage.project_id))["status"] == "translating"


def test_export_recovery_rolls_back_a_rejected_pair_and_retries(recovery_state, pg_pool):
    from psycopg.errors import CheckViolation

    storage, recovery = recovery_state
    export_id, job_id = _aged_export(storage, pg_pool, "rollback-render")
    with pg_pool.connection() as conn:
        conn.execute("""ALTER TABLE exports ADD CONSTRAINT reject_error
                        CHECK (status <> 'error') NOT VALID""")
    try:
        with pytest.raises(CheckViolation):
            asyncio.run(recovery.recover_jobs({"redis": None}))
        assert must(dal.get_job(job_id))["status"] == "running"
        assert _export_row(pg_pool, export_id) == ("pending", None)
    finally:
        with pg_pool.connection() as conn:
            conn.execute("ALTER TABLE exports DROP CONSTRAINT reject_error")
    asyncio.run(recovery.recover_jobs({"redis": None}))
    job = must(dal.get_job(job_id))
    assert job["status"] == "error"
    assert _export_row(pg_pool, export_id) == ("error", job["error"])


def test_export_recovery_repairs_only_unlocked_legacy_failure(recovery_state, pg_pool):
    storage, recovery = recovery_state
    export_id, job_id = _aged_export(storage, pg_pool, "partial-render", status="error")
    with pg_pool.connection() as conn:
        conn.execute("UPDATE jobs SET error='original error' WHERE id=%s", (job_id,))
    job = dal.get_job(job_id)
    with storage.export_lock(export_id):
        asyncio.run(recovery.recover_jobs({"redis": None}))
        assert _export_row(pg_pool, export_id) == ("pending", None)
    asyncio.run(recovery.recover_jobs({"redis": None}))
    assert _export_row(pg_pool, export_id) == ("error", "original error")
    assert dal.get_job(job_id) == job


def test_recovery_preserves_writer_outcome_before_supervisor_publication(recovery_state, pg_pool):
    storage, recovery = recovery_state
    pid = storage.project_id
    job_id = dal.create_job(pid, "parse", "handoff", run_id="handoff", status="running")
    dal.set_project_status(pid, "parsing")
    request = ExecutionRequest("parse", pid, "handoff")
    deps = replace(
        bindings.workflow_dependencies(current_context()), operation=lambda *_: "uploaded"
    )
    # The writer has returned and released the lock; its supervisor hasn't run yet.
    assert runner.execute(request, deps, preclaimed=True) == runner.WorkflowOutcome(
        "done", project_status="uploaded"
    )
    assert must(dal.get_job(job_id))["status"] == "running"
    with pg_pool.connection() as conn:
        conn.execute("UPDATE jobs SET updated_at=now()-interval '3 minutes' WHERE id=%s", (job_id,))
    asyncio.run(recovery.recover_jobs({"redis": None}))
    assert must(dal.get_job(job_id))["status"] == "done"
    assert must(dal.get_project(pid))["status"] == "uploaded"
    assert not storage.list_events(event_type="task_interrupted")
    # A late shutdown/abnormal-exit notification cannot overwrite the recovered success.
    runner.publish_outcome(request, deps, runner.WorkflowOutcome("interrupted", "paused"))
    assert must(dal.get_job(job_id))["status"] == "done"
    assert must(dal.get_project(pid))["status"] == "uploaded"


def test_export_lock_excludes_recovery_but_not_other_exports_or_translation(
    recovery_state, pg_pool
):
    storage, recovery = recovery_state
    active_export, active_job = _aged_export(storage, pg_pool, "active-render")
    orphan_export, orphan_job = _aged_export(storage, pg_pool, "orphan-render")
    with storage.export_lock(active_export):
        with storage.lock(blocking=False):
            with storage.export_lock(orphan_export, blocking=False):
                pass
        asyncio.run(recovery.recover_jobs({"redis": None}))
    assert must(dal.get_job(active_job))["status"] == "running"
    assert _export_row(pg_pool, active_export)[0] == "pending"
    assert must(dal.get_job(orphan_job))["status"] == "error"
    assert _export_row(pg_pool, orphan_export)[0] == "error"


def test_export_recovery_uses_export_queue_and_retains_live_queued_jobs(
    recovery_state, pg_pool, monkeypatch
):
    from arq.jobs import JobStatus

    storage, recovery = recovery_state
    queued = {}
    for remote_status in (
        JobStatus.queued,
        JobStatus.deferred,
        JobStatus.in_progress,
        JobStatus.complete,
        JobStatus.not_found,
    ):
        run_id = "export-" + remote_status.value
        queued[run_id] = (*_aged_export(storage, pg_pool, run_id, status="queued"), remote_status)
    checks = []

    class RemoteJob:
        def __init__(self, job_id, redis, *, _queue_name):
            self.job_id = job_id
            checks.append(_queue_name)

        async def status(self):
            return queued[self.job_id][2]

    monkeypatch.setattr(recovery, "Job", RemoteJob)
    asyncio.run(recovery.recover_jobs({"redis": None}))
    assert checks == ["wenyi:exports"] * 5
    for export_id, job_id, remote_status in queued.values():
        expected = (
            "queued"
            if remote_status in {JobStatus.queued, JobStatus.deferred, JobStatus.in_progress}
            else "error"
        )
        assert must(dal.get_job(job_id))["status"] == expected
        assert _export_row(pg_pool, export_id)[0] == (
            "pending" if expected == "queued" else "error"
        )


def test_failure_does_not_leave_project_busy_when_api_briefly_owns_lock(worker_state, pg_pool):
    import threading

    from wenyi_api.storage_pg import PostgresStorage

    pid = worker_state.project_id
    job = dal.create_job(
        pid, "translation", "failed-between-locks", run_id="failed-between-locks", status="running"
    )
    dal.set_project_status(pid, "translating")
    observer = PostgresStorage(pid, pg_pool, run_dir=worker_state.run_dir)
    acquired = threading.Event()

    def api_request():
        with observer.lock():
            acquired.set()
            # A concurrent API guard briefly owns the lock while reading status.
            threading.Event().wait(0.15)

    thread = threading.Thread(target=api_request)
    thread.start()
    assert acquired.wait(2)
    runner.record_terminal_status(
        ExecutionRequest("translation", pid, "failed-between-locks"),
        bindings.workflow_dependencies(current_context()),
        runner.WorkflowOutcome("error", error=RuntimeError("worker failed")),
    )
    thread.join(2)
    assert must(dal.get_job(job))["status"] == "error"
    assert must(dal.get_project(pid))["status"] == "error"


def test_export_render_uses_enqueued_config_snapshot(pg_storage, pg_pool, monkeypatch, tmp_path):
    from pathlib import Path

    from wenyi_backend.project_service import config_document
    from wenyi_core.formats.assemble import writer

    initialize(pg_storage, tmp_path)
    pid = pg_storage.project_id
    monkeypatch.setattr(dal, "get_pool", lambda: pg_pool)
    context = replace(
        current_context(),
        storage_for=lambda _: pg_storage,
        project_dir=lambda _: str(tmp_path / pid),
    )
    postgres_repository(current_context())._pool = pg_pool
    original_config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {"babeldoc_timeout": 123},
        }
    )
    snapshot = config_document(original_config)
    snapshot["output"]["punctuation_normalize"] = True
    export_id = dal.create_export(pid, "txt", {})
    job_id = dal.create_job(
        pid,
        "export",
        "snapshot-export",
        run_id="snapshot-export",
        params={"export_id": export_id},
        config_snapshot=snapshot,
    )
    changed_config = config_document(original_config)
    changed_config["pipeline"]["babeldoc_timeout"] = 999
    dal.set_project_config(pid, changed_config)
    rendered = []

    def assemble(store, source, **options):
        rendered.append(options)
        Path(options["out_path"]).write_text("rendered", encoding="utf-8")

    monkeypatch.setattr(writer, "assemble", assemble)
    exporting.execute(
        ExportRequest(
            pid, export_id, "snapshot-export", {"fmt": "txt", "punctuation_normalize": True}
        ),
        bindings.export_dependencies(context),
    )
    assert "punctuation_normalize" not in rendered[0]
    assert rendered[0]["babeldoc_timeout"] == 123
    assert must(dal.get_job(job_id))["status"] == "done"
    assert _export_row(pg_pool, export_id)[0] == "done"


def test_pause_monitor_cancels_waiting_model_without_progress_callback(worker_state, monkeypatch):
    import threading

    from wenyi_core.llm import factory

    pid = worker_state.project_id
    job_id = dal.create_job(pid, "translation", "monitor-cancel", run_id="monitor-cancel")
    dal.set_project_status(pid, "translating")
    entered = threading.Event()
    cancelled = threading.Event()
    finished = threading.Event()
    errors = []
    limits = RequestLimits(Config.from_dict({"llm": {"preset": "fake"}}).llm)

    class WaitingClient(FakeClient):
        def cancel(self):
            limits.cancel()
            cancelled.set()

    client = WaitingClient()
    monkeypatch.setattr(factory, "build_client", lambda _: client)

    def wait_for_model(*_):
        # The request produces no progress callbacks while waiting on a permit or retry.
        entered.set()
        if not cancelled.wait(3):
            raise AssertionError("Pause monitor did not cancel the waiting client")
        limits.check()

    monkeypatch.setattr(operations, "book_operation", wait_for_model)

    def execute():
        try:
            execute_workflow("translation", pid, "monitor-cancel")
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()

    thread = threading.Thread(target=copy_context().run, args=(execute,))
    thread.start()
    try:
        assert entered.wait(2)
        dal.set_project_status(pid, "pausing")
        # The watcher polls every 250 ms; allow scheduling/DB latency without
        # requiring an incidental progress callback to notice the request.
        assert cancelled.wait(2)
        assert finished.wait(2)
    finally:
        cancelled.set()
        thread.join(3)
    assert not errors
    assert not thread.is_alive()
    assert must(dal.get_project(pid))["status"] == "paused"
    assert must(dal.get_job(job_id))["status"] == "paused"
    assert must(dal.get_project(pid))["error"] is None
    assert must(dal.get_job(job_id))["error"] is None

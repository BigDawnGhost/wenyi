"""Independent local workflows, bounded exports and durable restart contracts."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import cast

import anyio
import pytest
from desktop_test_support import initialize
from starlette.websockets import WebSocketDisconnect
from wenyi_backend.context import current_context, use_context
from wenyi_backend.execution import bindings, exporting
from wenyi_backend.execution.contracts import ExportRequest
from wenyi_desktop import local_runtime
from wenyi_desktop.local_backend import LocalBackend
from wenyi_desktop.local_runtime import LocalRuntime, ProgressHub
from wenyi_desktop.main import DesktopServices, create_context

# These cases drive one LocalRuntime through admission, supervision and shutdown.
# Their assertions depend on how the event loop interleaves those tasks, so they
# stay on a single worker: under -n auto the loop can schedule a supervisor
# before or after the test looks, which is a scheduling difference rather than a
# behaviour difference. --dist loadgroup (already used in CI) keeps them together.
pytestmark = pytest.mark.xdist_group("local-runtime")


@pytest.fixture
def catalog(tmp_path):
    context = create_context(tmp_path / "desktop")
    backend = context.repository
    assert isinstance(backend, LocalBackend)
    try:
        with use_context(context):
            yield backend
    finally:
        backend.close()


def project():
    return current_context().repository.create_project("Runtime", "en", "zh", {})


def enqueue(runtime, pid, run, kind="translation"):
    identity = current_context().repository.create_job(pid, kind, run, run_id=run)
    runtime.enqueue("run_" + kind, _job_id=run, project_id=pid, run_id=run)
    return identity


def test_export_failure_rolls_back_and_restart_unblocks_deletion(catalog):
    pid = project()
    admitted = catalog.admit_export(pid, "txt", {}, "run", {}, source={})
    with catalog.transaction() as conn:
        conn.execute("""CREATE TRIGGER reject_error BEFORE UPDATE ON exports
            WHEN json_extract(NEW.document, '$.status') = 'error'
            BEGIN SELECT RAISE(ABORT, 'failure write interrupted'); END""")

    def render(_):
        raise ValueError("render failed")

    deps = replace(bindings.export_dependencies(current_context()), render=render)
    with pytest.raises(sqlite3.IntegrityError, match="failure write interrupted"):
        asyncio.run(exporting.run(ExportRequest(pid, admitted.export_id, "run"), deps))
    assert catalog.get_job(admitted.job_id)["status"] == "running"
    assert catalog.list_exports(pid)[0]["status"] == "running"
    with catalog.transaction() as conn:
        conn.execute("DROP TRIGGER reject_error")

    async def restart():
        context = create_context(catalog.workspace)
        backend = context.repository
        assert isinstance(backend, LocalBackend)
        try:
            LocalRuntime(backend, context).recover(startup=True)
            job = backend.get_job(admitted.job_id)
            assert job is not None and job["status"] == "error"
            export = backend.list_exports(pid)[0]
            assert (export["status"], export["error"]) == ("error", job["error"])
            backend.remove_project(pid)
        finally:
            backend.close()

    asyncio.run(restart())


@pytest.mark.parametrize("status", ["pending", "running"])
def test_recovery_finishes_legacy_export_failure_only_after_writer_unlocks(catalog, status):
    pid = project()
    admitted = catalog.admit_export(pid, "txt", {}, "partial", {}, source={})
    catalog.set_job_status(admitted.job_id, "error", "original render failure")
    catalog.set_export_status(admitted.export_id, status)
    job = catalog.get_job(admitted.job_id)

    async def recover():
        runtime = LocalRuntime(catalog, current_context())
        with closing(catalog.storage_for(pid)) as storage, storage.export_lock(admitted.export_id):
            await asyncio.to_thread(runtime.recover, startup=True)
            assert catalog.list_exports(pid)[0]["status"] == status
        runtime.recover(startup=True)
        assert catalog.get_job(admitted.job_id) == job
        export = catalog.list_exports(pid)[0]
        assert (export["status"], export["error"]) == ("error", "original render failure")
        assert not catalog.recoverable_jobs()
        catalog.remove_project(pid)

    asyncio.run(recover())


def test_legacy_repair_refuses_other_projects_malformed_ids_and_ambiguous_owners(catalog):
    pid, other = project(), project()
    eid = catalog.create_export(pid, "txt", {})
    for name, owner, ref in [("wrong-project", other, eid), ("string-id", pid, str(eid))]:
        catalog.create_job(owner, "export", name, params={"export_id": ref}, status="error")
    assert not catalog.recoverable_jobs()
    assert catalog.list_exports(pid)[0]["status"] == "pending"

    for run in ["first-claim", "second-claim"]:
        catalog.create_job(pid, "export", run, params={"export_id": eid}, status="error")

    async def recover():
        LocalRuntime(catalog, current_context()).recover(startup=True)

    asyncio.run(recover())
    assert catalog.list_exports(pid)[0]["status"] == "pending"


def test_failed_duplicate_startup_cannot_interrupt_an_export_or_overwrite_its_success(catalog):
    pid = project()
    admitted = catalog.admit_export(pid, "txt", {}, "live", {}, source={})
    request = ExportRequest(pid, admitted.export_id, "live")
    started, release = threading.Event(), threading.Event()
    renders = []

    def render(_):
        started.set()
        assert release.wait(10)
        renders.append(True)
        output = catalog.project_dir(pid) / "exports" / "complete.txt"
        output.parent.mkdir(exist_ok=True)
        output.write_text("complete", encoding="utf-8")
        return str(output)

    def fail_startup(_):
        raise OSError("cannot open export lock")

    deps = replace(bindings.export_dependencies(current_context()), render=render)

    async def run():
        writer = asyncio.create_task(exporting.run(request, deps))
        try:
            assert await asyncio.to_thread(started.wait, 5)
            with pytest.raises(OSError, match="cannot open export lock"):
                await exporting.run(request, replace(deps, storage_for=fail_startup))
            assert catalog.get_job(admitted.job_id)["status"] == "running"
            assert catalog.list_exports(pid)[0]["status"] == "running"
        finally:
            release.set()
            await writer
        # Simulate a delayed failure report and deliveries with and without a run identity.
        with closing(catalog.storage_for(pid)) as store, store.export_lock(admitted.export_id):
            assert not catalog.fail_export(pid, admitted.export_id, "late", job_id=admitted.job_id)
        await exporting.run(request, deps)
        await exporting.run(replace(request, run_id=None), deps)
        assert renders == [True]
        assert catalog.get_job(admitted.job_id)["status"] == "done"
        assert catalog.list_exports(pid)[0]["status"] == "done"

    asyncio.run(run())


def test_jobless_export_render_failure_stays_scoped_to_its_project(catalog):
    pid, other = project(), project()
    eid = catalog.create_export(pid, "txt", {})

    def render(_):
        raise ValueError("jobless render failed")

    deps = replace(bindings.export_dependencies(current_context()), render=render)
    asyncio.run(exporting.run(ExportRequest(other, eid), deps))
    assert catalog.list_exports(pid)[0]["status"] == "pending"
    with pytest.raises(ValueError, match="jobless render failed"):
        asyncio.run(exporting.run(ExportRequest(pid, eid), deps))
    row = catalog.list_exports(pid)[0]
    assert (row["status"], row["error"]) == ("error", "jobless render failed")


def test_workspace_second_owner_is_rejected_and_release_allows_restart(catalog):
    async def run():
        first = LocalRuntime(catalog, current_context())
        second = LocalRuntime(catalog, current_context())
        await first.start()
        try:
            with pytest.raises(RuntimeError, match="already open"):
                await second.start()
            assert first.accepting
        finally:
            await asyncio.wait_for(first.stop(), 3)
        await second.start()
        await asyncio.wait_for(second.stop(), 3)

    asyncio.run(run())


@pytest.mark.parametrize("count", [3, 8])
def test_workflows_overlap_without_occupying_the_default_executor(catalog, monkeypatch, count):
    from wenyi_backend.execution import runner

    async def run():
        context = current_context()
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        runtime = LocalRuntime(catalog, context)
        started = {f"parallel-{index}": asyncio.Event() for index in range(count)}
        release = threading.Event()
        owners = {}

        def execute(request, dependencies, stop):
            pid, run_id = request.project_id, request.run_id
            owners[run_id] = (current_context(), threading.get_ident(), pid)
            job = dependencies.jobs.get_job_by_arq_id(run_id)
            dependencies.jobs.set_job_status(job["id"], "running")
            loop.call_soon_threadsafe(started[run_id].set)
            assert release.wait(10), "The test did not release its synchronous workflows"
            dependencies.jobs.set_job_status(job["id"], "done")

        monkeypatch.setattr(runner, "execute", execute)
        await runtime.start()
        try:
            for run_id in started:
                enqueue(runtime, project(), run_id)
            await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started.values())), 3)
            assert all(owner is context for owner, _, _ in owners.values())
            assert len({thread for _, thread, _ in owners.values()}) == count
            assert len({pid for _, _, pid in owners.values()}) == count
            assert not runtime.idle
            assert (
                await asyncio.wait_for(asyncio.to_thread(lambda: "responsive"), 1) == "responsive"
            )
        finally:
            release.set()
            await asyncio.wait_for(runtime.stop(), 5)
        assert runtime.idle
        assert all(job["status"] == "done" for job in catalog.all_jobs())

    asyncio.run(run())


def test_diagnostics_distinguish_runner_timeout_from_user_cancellation(catalog, monkeypatch):
    import io

    from wenyi_backend.workers import tasks
    from wenyi_desktop.diagnostics import Reporter

    stream = io.StringIO()
    reporter = Reporter(stream)

    async def execute(ctx, **values):
        await asyncio.Future()

    monkeypatch.setattr(tasks, "run_translation", execute)

    async def run():
        runtime = LocalRuntime(catalog, current_context(), diagnostics=reporter)
        runtime.accepting = True
        queue = asyncio.Queue()
        await queue.put(
            ("run_translation", {"project_id": "fake-private-project", "run_id": "run"}, "run")
        )
        await queue.put(None)
        await asyncio.wait_for(runtime._consume(queue, 0.01), 3)
        assert runtime.idle

    try:
        asyncio.run(run())
    finally:
        reporter.close()
    rows = [
        json.loads(line.removeprefix("WENYI_DIAGNOSTIC "))
        for line in stream.getvalue().splitlines()
    ]
    assert [row["event"] for row in rows] == ["task_started", "task_timeout", "task_cancelled"]
    assert all(row["attributes"]["kind"] == "translation" for row in rows)
    assert len({row["attributes"]["run_ref"] for row in rows}) == 1
    assert "fake-private-project" not in stream.getvalue()


def notice_payloads(stream):
    return [
        json.loads(line.removeprefix("WENYI_NOTICE "))
        for line in stream.getvalue().splitlines()
        if line.startswith("WENYI_NOTICE ")
    ]


def test_failure_notice_uses_the_catalog_name_and_a_bounded_reason(catalog, monkeypatch):
    import io

    from wenyi_backend.workers import tasks
    from wenyi_desktop.diagnostics import Reporter

    stream = io.StringIO()
    reporter = Reporter(stream)

    async def execute(ctx, *, project_id, run_id, **values):
        job = current_context().repository.get_job_by_arq_id(run_id)
        assert job is not None
        # The shared runner persists the terminal status before it re-raises.
        current_context().repository.set_job_status(job["id"], "error", error="fake-private-error")
        raise ValueError("fake-private-error")

    monkeypatch.setattr(tasks, "run_translation", execute)

    async def run():
        runtime = LocalRuntime(catalog, current_context(), diagnostics=reporter)
        pid = project()
        assert catalog.create_job(pid, "translation", "failed", run_id="failed")
        with pytest.raises(ValueError):
            await runtime._run_observed(
                "run_translation", {"project_id": pid, "run_id": "failed"}, "failed"
            )

    try:
        asyncio.run(run())
    finally:
        reporter.close()
    notices = notice_payloads(stream)
    assert len(notices) == 1
    assert notices[0]["kind"] == "task_failed"
    assert notices[0]["project_name"] == "Runtime"
    assert notices[0]["task"] == "translation"
    assert notices[0]["reason"] == "invalid"
    assert notices[0]["run_id"] == "failed"
    assert "fake-private-error" not in stream.getvalue()
    diagnostic = [
        line for line in stream.getvalue().splitlines() if line.startswith("WENYI_DIAGNOSTIC ")
    ]
    assert diagnostic
    assert all("Runtime" not in line for line in diagnostic)


def test_cancelled_workflow_sends_no_status_notice(catalog, monkeypatch):
    import io

    from wenyi_backend.workers import tasks
    from wenyi_desktop.diagnostics import Reporter

    stream = io.StringIO()
    reporter = Reporter(stream)

    async def execute(ctx, **values):
        raise asyncio.CancelledError

    monkeypatch.setattr(tasks, "run_translation", execute)

    async def run():
        runtime = LocalRuntime(catalog, current_context(), diagnostics=reporter)
        pid = project()
        assert catalog.create_job(pid, "translation", "cancelled", run_id="cancelled")
        with pytest.raises(asyncio.CancelledError):
            await runtime._run_observed(
                "run_translation", {"project_id": pid, "run_id": "cancelled"}, "cancelled"
            )

    try:
        asyncio.run(run())
    finally:
        reporter.close()
    assert notice_payloads(stream) == []


@pytest.mark.parametrize(
    ("name", "task", "status", "expected"),
    [
        ("run_prepare", "prepare", "prepared", "prepare_completed"),
        ("run_translation", "translation", "done", "project_completed"),
        # A paused run returns normally too.
        ("run_translation", "translation", "paused", None),
    ],
)
def test_completion_notice_requires_the_persisted_terminal_status(
    catalog, monkeypatch, name, task, status, expected
):
    import io

    from wenyi_backend.workers import tasks
    from wenyi_desktop.diagnostics import Reporter

    stream = io.StringIO()
    reporter = Reporter(stream)

    async def execute(ctx, *, project_id, run_id, **values):
        job = current_context().repository.get_job_by_arq_id(run_id)
        assert job is not None
        current_context().repository.set_job_status(job["id"], "done")
        current_context().repository.set_project_status(project_id, status)

    monkeypatch.setattr(tasks, name, execute)

    async def run():
        runtime = LocalRuntime(catalog, current_context(), diagnostics=reporter)
        pid = project()
        assert catalog.create_job(pid, task, "finished", run_id="finished")
        await runtime._run_observed(name, {"project_id": pid, "run_id": "finished"}, "finished")

    try:
        asyncio.run(run())
    finally:
        reporter.close()
    notices = notice_payloads(stream)
    if expected is None:
        assert notices == []
        return
    assert len(notices) == 1
    assert notices[0]["kind"] == expected
    assert notices[0]["task"] == task
    assert notices[0]["project_name"] == "Runtime"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("queued", True),
        ("running", True),
        ("done", False),
        ("error", False),
        ("paused", False),
        ("interrupted", False),
    ],
)
def test_timeout_notice_requires_an_active_job_and_a_durable_stop(
    catalog, monkeypatch, status, expected
):
    import io

    from wenyi_backend.workers import tasks
    from wenyi_desktop.diagnostics import Reporter

    async def never_finishes(ctx, **values):
        await asyncio.Future()

    monkeypatch.setattr(tasks, "run_translation", never_finishes)

    stream = io.StringIO()
    reporter = Reporter(stream)

    async def run():
        runtime = LocalRuntime(catalog, current_context(), diagnostics=reporter)
        runtime.accepting = True
        pid = project()
        job = catalog.create_job(pid, "translation", "timed-out", run_id="timed-out")
        assert job
        catalog.set_job_status(job, status)
        await runtime._run_job(
            "run_translation",
            {"project_id": pid, "run_id": "timed-out"},
            "timed-out",
            0.01,
        )

    try:
        asyncio.run(run())
    finally:
        reporter.close()
    payloads = notice_payloads(stream)
    if expected:
        assert len(payloads) == 1
        assert payloads[0]["kind"] == "task_timeout"
        assert payloads[0]["reason"] == "timeout"
    else:
        assert payloads == []


@pytest.mark.parametrize("stop", ["timeout", "cancel", "pause"])
def test_real_workflow_status_notices_follow_the_stop_cause(catalog, monkeypatch, stop):
    import io
    import time

    from wenyi_backend.execution import bindings
    from wenyi_desktop.diagnostics import Reporter

    stream = io.StringIO()
    reporter = Reporter(stream)

    async def run():
        context = current_context()
        runtime = LocalRuntime(catalog, context, diagnostics=reporter)
        services = context.telemetry
        assert isinstance(services, DesktopServices)
        services.runtime = runtime
        started = asyncio.Event()
        loop = asyncio.get_running_loop()

        def operation(request, storage, progress, bind_client, **kwargs):
            loop.call_soon_threadsafe(started.set)
            # Keep the real adapter and runner: progress observes their cooperative
            # stop signal and the runner persists "paused" before returning.
            for index in range(1000):
                time.sleep(0.01)
                progress(index, 1000, "Offline workflow")
            raise AssertionError("The workflow did not receive its stop signal")

        monkeypatch.setattr(bindings, "run_operation", operation)
        await runtime.start()
        task = None
        try:
            pid, storage = initialize(catalog)
            storage.close()
            catalog.set_project_status(pid, "translating")
            assert catalog.create_job(pid, "translation", "observed-stop", run_id="observed-stop")
            task = asyncio.create_task(
                runtime._run_job(
                    "run_translation",
                    {"project_id": pid, "run_id": "observed-stop"},
                    "observed-stop",
                    1 if stop == "timeout" else 10,
                )
            )
            await asyncio.wait_for(started.wait(), 3)
            if stop == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                if stop == "pause":
                    catalog.set_project_status(pid, "paused")
                await asyncio.wait_for(asyncio.shield(task), 3)
            assert catalog.get_job_by_arq_id("observed-stop")["status"] == "paused"
            assert catalog.catalog_project(pid)["status"] == "paused"
            assert runtime.idle
        finally:
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await runtime.stop()
            services.runtime = None

    try:
        asyncio.run(run())
    finally:
        reporter.close()
    payloads = notice_payloads(stream)
    if stop == "timeout":
        assert len(payloads) == 1
        assert payloads[0]["kind"] == "task_timeout"
        assert payloads[0]["reason"] == "timeout"
        assert payloads[0]["run_id"] == "observed-stop"
    else:
        assert payloads == []


def test_scheduling_queries_ignore_history_and_recovery_only_reads_identities(catalog, monkeypatch):
    pid, other = project(), project()
    with catalog.transaction() as conn:
        catalog.create_job(pid, "parse", "older", run_id="older", connection=conn)
        catalog.create_job(
            pid, "parse", "delivery", run_id="current", status="running", connection=conn
        )
        for i in range(1000):
            catalog.create_job(pid, "parse", f"done-{i}", status="done", connection=conn)
        catalog.create_job(pid, "review", "review", run_id="review", connection=conn)
        catalog.create_job(other, "parse", "other", run_id="other", connection=conn)
        catalog.create_job(pid, "export", "export", run_id="export", connection=conn)

    transaction = catalog.transaction

    @contextmanager
    def bounded_query(*args, **kwargs):
        with transaction(*args, **kwargs) as conn:
            # Refuse even SQL-only scans through the completed jobs.
            conn.set_progress_handler(lambda: 1, 2000)
            yield conn

    monkeypatch.setattr(catalog, "transaction", bounded_query)
    assert catalog.latest_workflow_job(pid)["run_id"] == "review"
    candidates = catalog.recoverable_jobs()
    assert [job["arq_job_id"] for job in candidates] == [
        "export",
        "other",
        "review",
        "delivery",
        "older",
    ]
    assert all(set(job) == {"run_id", "arq_job_id", "updated_at"} for job in candidates)
    assert catalog.active_run_id(pid, "parse") == "current"
    assert catalog.active_run_id(pid, "translation") is None


@pytest.mark.parametrize("status", ["queued", "running"])
def test_recovery_pauses_orphan_workflows_and_fails_exports(catalog, status):
    async def run():
        pid, other = project(), project()
        job = current_context().repository.create_job(pid, "translation", "orphan", run_id="orphan")
        current_context().repository.set_job_status(job, status)
        current_context().repository.set_project_status(pid, "translating")
        export = catalog.admit_export(other, "txt", {}, "orphan-export", {}, source={})
        current_context().repository.set_job_status(export.job_id, status)
        runtime = LocalRuntime(catalog, current_context())
        await runtime.start()
        try:
            job_row = current_context().repository.get_job(job)
            assert job_row is not None and job_row["status"] == "interrupted"
            project_row = current_context().repository.get_project(pid)
            assert project_row is not None and project_row["status"] == "paused"
            export_row = current_context().repository.get_job(export.job_id)
            assert export_row is not None and export_row["status"] == "error"
            assert catalog.list_exports(other)[0]["id"] == export.export_id
            assert catalog.list_exports(other)[0]["status"] == "error"
        finally:
            await asyncio.wait_for(runtime.stop(), 3)

    asyncio.run(run())


def test_duplicate_delivery_and_independent_two_export_slots(catalog, monkeypatch):
    from wenyi_backend.workers import tasks

    async def run():
        runtime = LocalRuntime(catalog, current_context())
        release = asyncio.Event()
        workflow_started = asyncio.Event()
        other_workflow_started = asyncio.Event()
        exports_started = asyncio.Event()
        calls = []

        async def execute(ctx, *, project_id, run_id, **values):
            calls.append(run_id)
            job = current_context().repository.get_job_by_arq_id(run_id)
            assert job is not None
            current_context().repository.set_job_status(job["id"], "running")
            if run_id == "workflow":
                workflow_started.set()
            if run_id == "other-workflow":
                other_workflow_started.set()
            if len([value for value in calls if value.startswith("export")]) == 2:
                exports_started.set()
            await release.wait()
            current_context().repository.set_job_status(job["id"], "done")

        monkeypatch.setattr(tasks, "run_translation", execute)
        monkeypatch.setattr(tasks, "run_export", execute)
        await runtime.start()
        try:
            pid = project()
            enqueue(runtime, pid, "workflow")
            runtime.enqueue(
                "run_translation", _job_id="workflow", project_id=pid, run_id="workflow"
            )
            await asyncio.wait_for(workflow_started.wait(), 3)
            enqueue(runtime, project(), "other-workflow")
            for index in range(3):
                enqueue(runtime, project(), f"export-{index}", "export")
            await asyncio.wait_for(other_workflow_started.wait(), 3)
            await asyncio.wait_for(exports_started.wait(), 3)
            assert calls.count("workflow") == 1
            assert "other-workflow" in calls
            assert "export-2" not in calls
            release.set()
            await asyncio.wait_for(asyncio.gather(*tuple(runtime._workflows)), 3)
            await asyncio.wait_for(runtime.export_queue.join(), 3)
            runtime.enqueue(
                "run_translation", _job_id="workflow", project_id=pid, run_id="workflow"
            )
            assert calls.count("workflow") == 1
        finally:
            release.set()
            await asyncio.wait_for(runtime.stop(), 3)

    asyncio.run(run())


def test_export_queue_remains_bounded_and_shutdown_fails_unstarted_exports(catalog):
    async def run():
        runtime = LocalRuntime(catalog, current_context())
        assert runtime.export_queue.maxsize == 128
        # Exercise overflow and durable draining, not a 128-job disk benchmark.
        # No consumers are started, so admission remains deterministic.
        runtime.export_queue = asyncio.Queue(maxsize=2)
        runtime.accepting = True
        pid = project()
        for index in range(runtime.export_queue.maxsize):
            run_id = f"export-{index}"
            export = catalog.admit_export(pid, "txt", {}, run_id, {}, source={})
            runtime.enqueue(
                "run_export",
                _job_id=run_id,
                project_id=pid,
                run_id=run_id,
                export_id=export.export_id,
            )
        overflow = catalog.admit_export(pid, "txt", {}, "overflow", {}, source={})
        with pytest.raises(asyncio.QueueFull):
            runtime.enqueue(
                "run_export",
                _job_id="overflow",
                project_id=pid,
                run_id="overflow",
                export_id=overflow.export_id,
            )
        assert "overflow" not in runtime._submitted
        await asyncio.wait_for(runtime.stop(), 10)
        assert runtime.idle
        assert all(
            row["status"] == "error" for row in catalog.all_jobs() if row["run_id"] != "overflow"
        )
        with pytest.raises(RuntimeError, match="not accepting"):
            runtime.enqueue("run_parse")

    asyncio.run(run())


@pytest.mark.parametrize("supervisor_started", [False, True])
def test_shutdown_owns_every_workflow_before_worker_entry(catalog, monkeypatch, supervisor_started):
    from wenyi_backend.workers import tasks

    async def never_execute(*args, **kwargs):
        pytest.fail("Shutdown must not enter an unstarted domain workflow")

    monkeypatch.setattr(tasks, "run_translation", never_execute)

    async def run():
        runtime = LocalRuntime(catalog, current_context())
        runtime.accepting = True
        # Several unstarted workflows, without allocating model or worker threads. The former
        # fixed admission queue is gone (enqueue creates a task directly), so this asserts
        # ownership rather than a capacity boundary; the export queue keeps its own 128 cap.
        for index in range(8):
            pid = project()
            catalog.set_project_status(pid, "translating")
            enqueue(runtime, pid, f"unstarted-{index}")
        assert not runtime.idle
        if supervisor_started:
            # Supervisors create their children; stop before those children enter the adapter.
            await asyncio.sleep(0)
            assert len(runtime._active) == 8
        await runtime.stop()
        assert runtime.idle
        assert all(row["status"] == "interrupted" for row in catalog.all_jobs())
        assert all(row["status"] == "paused" for row in catalog.list_projects())

    asyncio.run(run())


def test_thread_allocation_failure_terminates_only_its_workflow(catalog, monkeypatch):
    from wenyi_backend.execution import runner

    allocations = []

    def executor(**kwargs):
        allocations.append(kwargs)
        if len(allocations) == 1:
            raise RuntimeError("No workflow thread available")
        return ThreadPoolExecutor(**kwargs)

    def execute(request, dependencies, stop):
        job = dependencies.jobs.get_job_by_arq_id(request.run_id)
        dependencies.jobs.set_job_status(job["id"], "done")

    monkeypatch.setattr(local_runtime, "ThreadPoolExecutor", executor)
    monkeypatch.setattr(runner, "execute", execute)

    async def run():
        runtime = LocalRuntime(catalog, current_context())
        await runtime.start()
        try:
            failed = project()
            enqueue(runtime, failed, "failed")
            enqueue(runtime, project(), "healthy")
            await asyncio.wait_for(asyncio.gather(*tuple(runtime._workflows)), 3)
            assert runtime.idle
            assert catalog.get_project(failed)["status"] == "error"
            assert catalog.get_job_by_arq_id("failed")["error"] == "No workflow thread available"
            assert catalog.get_job_by_arq_id("healthy")["status"] == "done"
        finally:
            await asyncio.wait_for(runtime.stop(), 3)

    asyncio.run(run())


def test_shutdown_waits_for_all_parallel_writers(catalog, monkeypatch):
    from wenyi_backend.execution import runner

    async def run():
        loop = asyncio.get_running_loop()
        runtime = LocalRuntime(catalog, current_context())
        started = [asyncio.Event() for _ in range(3)]
        stopping = [asyncio.Event() for _ in range(3)]
        finished = [asyncio.Event() for _ in range(3)]
        release = [threading.Event() for _ in range(3)]

        def execute(request, dependencies, stop):
            run_id = request.run_id
            index = int(run_id)
            job = dependencies.jobs.get_job_by_arq_id(run_id)
            dependencies.jobs.set_job_status(job["id"], "running")
            loop.call_soon_threadsafe(started[index].set)
            assert stop.wait(5)
            loop.call_soon_threadsafe(stopping[index].set)
            assert release[index].wait(5)
            dependencies.jobs.set_job_status(job["id"], "paused")
            loop.call_soon_threadsafe(finished[index].set)

        monkeypatch.setattr(runner, "execute", execute)
        await runtime.start()
        shutdown = None
        try:
            for index in range(3):
                enqueue(runtime, project(), str(index))
            await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started)), 3)
            shutdown = asyncio.create_task(runtime.stop())
            await asyncio.wait_for(asyncio.gather(*(event.wait() for event in stopping)), 3)
            release[0].set()
            await asyncio.wait_for(finished[0].wait(), 3)
            assert not shutdown.done()
            assert not runtime.idle
            assert not runtime.accepting
        finally:
            for event in release:
                event.set()
            if shutdown is not None:
                await asyncio.wait_for(shutdown, 5)
            else:
                await runtime.stop()
        assert all(event.is_set() for event in finished)
        assert runtime.idle
        assert all(job["status"] == "paused" for job in catalog.all_jobs())

    asyncio.run(run())


def test_progress_cache_is_bounded_expires_and_persists_latest(catalog, monkeypatch):
    async def run():
        clock = [100.0]
        monkeypatch.setattr(local_runtime, "time", SimpleNamespace(monotonic=lambda: clock[0]))
        hub = ProgressHub(catalog, asyncio.get_running_loop())
        pid = project()
        for index in range(257):
            hub.set(f"cache:{index}", str(index), ex=10)
        assert hub.get("cache:0") is None
        assert hub.get("cache:256") == "256"
        clock[0] += 11
        assert hub.get("cache:256") is None
        with hub.subscribe(pid) as queue:
            for index in range(65):
                hub._deliver(f"project:{pid}", str(index))
            assert queue.qsize() == 64
            assert queue.get_nowait() == "1"
            hub._deliver("project:unrelated", "not ours")
            assert queue.qsize() == 63
        latest = {
            "project_id": pid,
            "run_id": "run-latest",
            "done": 2,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        hub.set(f"project:{pid}:progress", json.dumps({**latest, "done": 1}), ex=60)
        hub.set(f"project:{pid}:progress", json.dumps(latest), ex=60)
        await hub.flush()
        assert catalog.load_progress(pid) == latest
        workspace = catalog.workspace
        catalog.close()
        reopened = create_context(workspace)
        reopened_backend = reopened.repository
        assert isinstance(reopened_backend, LocalBackend)
        try:
            assert local_runtime.progress_snapshot(reopened_backend, None, pid) == latest
        finally:
            reopened_backend.close()

    asyncio.run(run())


@pytest.mark.parametrize("newer_pending", [False, True])
def test_progress_flush_waits_for_inflight_save(catalog, monkeypatch, newer_pending):
    async def run():
        hub = ProgressHub(catalog, asyncio.get_running_loop())
        pid = project()
        key = f"project:{pid}:progress"
        first = {"project_id": pid, "done": 1}
        latest = {**first, "done": 2} if newer_pending else first
        saving = asyncio.Event()
        release = asyncio.Event()
        second_started = asyncio.Event()
        submitted = []
        to_thread = asyncio.to_thread

        async def delayed_save(function, *args, **kwargs):
            if function == catalog.save_progress:
                submitted.append(args[1])
                if args[1] == first:
                    saving.set()
                    await release.wait()
            return await to_thread(function, *args, **kwargs)

        async def flush_again():
            second_started.set()
            await hub.flush()

        monkeypatch.setattr(asyncio, "to_thread", delayed_save)
        hub.set(key, json.dumps(first), ex=60)
        first_flush = asyncio.create_task(hub.flush())
        second_flush = None
        try:
            await asyncio.wait_for(saving.wait(), 3)
            if newer_pending:
                hub.set(key, json.dumps(latest), ex=60)
            second_flush = asyncio.create_task(flush_again())
            await asyncio.wait_for(second_started.wait(), 3)
            assert not second_flush.done(), "Flush returned before the in-flight save completed"
            assert submitted == [first], "Progress saves must not overlap"
        finally:
            release.set()
            tasks = [first_flush] + ([second_flush] if second_flush is not None else [])
            await asyncio.wait_for(asyncio.gather(*tasks), 3)
        assert submitted == ([first, latest] if newer_pending else [first])
        assert catalog.load_progress(pid) == latest

    asyncio.run(run())


def test_websocket_first_frame_auth_snapshot_and_project_run_identity(desktop):
    client, backend, _ = desktop
    pid, store = initialize(backend)
    with client.websocket_connect(f"/ws/projects/{pid}/progress") as ws:
        ws.send_json({"token": "wrong"})
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
        assert error.value.code == 1008
    with client.websocket_connect(f"/ws/projects/{pid}/progress") as ws:
        ws.send_json({"token": "offline-test-token"})
        snapshot = ws.receive_json()
        assert snapshot["kind"] == "snapshot"
        assert snapshot["project"]["id"] == pid
        assert snapshot["chapters"][0]["index"] == 0
        payload = {"kind": "progress", "project_id": pid, "run_id": "visible-run", "done": 1}
        client.app.state.backend.telemetry.connect().publish(f"project:{pid}", json.dumps(payload))
        assert ws.receive_json() == payload
    store.close()


def test_an_idle_progress_hub_still_sends_a_heartbeat(catalog, monkeypatch):
    from wenyi_desktop import main as module
    from wenyi_desktop.main import DesktopServices

    async def run():
        pid = project()
        hub = ProgressHub(catalog, asyncio.get_running_loop())
        services = DesktopServices(catalog)
        services.runtime = cast(LocalRuntime, SimpleNamespace(hub=hub))
        # A short deadline keeps the test fast; the relay reads this constant.
        monkeypatch.setattr(module, "HEARTBEAT_SECONDS", 0.05)
        sent = []
        heartbeats = asyncio.Event()

        def signal_heartbeat() -> None:
            if sum(frame.get("kind") == "heartbeat" for frame in sent) >= 2:
                heartbeats.set()

        async def send_json(payload):
            sent.append(payload)
            signal_heartbeat()

        async def send_text(payload):
            sent.append(json.loads(payload))
            signal_heartbeat()

        async def receive():
            # Heartbeats alone end the relay, so no peer is needed to close it.
            await asyncio.wait_for(heartbeats.wait(), 5)
            return {"type": "websocket.disconnect"}

        await services.relay(
            SimpleNamespace(send_json=send_json, send_text=send_text, receive=receive), pid
        )
        assert sent[0]["kind"] == "snapshot"
        assert [frame for frame in sent if frame.get("kind") == "heartbeat"]
        assert hub._subscribers == {}

    anyio.run(run)


def test_progress_after_heartbeats_is_delivered_and_all_receivers_are_drained(catalog, monkeypatch):
    from wenyi_desktop import main as module
    from wenyi_desktop.main import DesktopServices

    async def run():
        pid = project()
        hub = ProgressHub(catalog, asyncio.get_running_loop())
        services = DesktopServices(catalog)
        services.runtime = cast(LocalRuntime, SimpleNamespace(hub=hub))
        monkeypatch.setattr(module, "HEARTBEAT_SECONDS", 0.01)
        sent = asyncio.Queue()
        idle = asyncio.Event()
        disconnected = asyncio.Event()
        heartbeats = 0
        receivers = []
        create_task = asyncio.create_task

        def track(coro, **kwargs):
            task = create_task(coro, **kwargs)
            receivers.append(task)
            return task

        monkeypatch.setattr(asyncio, "create_task", track)

        async def send_json(payload):
            assert payload["kind"] == "snapshot"

        async def send_text(payload):
            nonlocal heartbeats
            frame = json.loads(payload)
            if frame["kind"] == "heartbeat":
                heartbeats += 1
                if heartbeats == 2:
                    # Once idle delivery is proven, no timer competes with the
                    # data frames. The test is driven by events, not fixed sleeps.
                    monkeypatch.setattr(module, "HEARTBEAT_SECONDS", 60)
                    idle.set()
            else:
                sent.put_nowait(frame)

        async def receive():
            await disconnected.wait()
            return {"type": "websocket.disconnect"}

        relay = create_task(
            services.relay(
                SimpleNamespace(send_json=send_json, send_text=send_text, receive=receive), pid
            )
        )
        frames = [
            {"kind": "progress", "done": 1},
            {"kind": "progress", "done": 2},
            {"kind": "error", "message": "Synthetic task failure"},
        ]
        try:
            await asyncio.wait_for(idle.wait(), 3)
            for frame in frames:
                frame.update(project_id=pid, run_id="after-idle")
                hub.publish(f"project:{pid}", json.dumps(frame))
            for expected in frames:
                assert await asyncio.wait_for(sent.get(), 3) == expected
        finally:
            disconnected.set()
            await asyncio.wait_for(relay, 3)
        assert receivers and all(task.done() for task in receivers)
        assert hub._subscribers == {}

    anyio.run(run)


def test_progress_relay_cancellation_drains_children_and_unsubscribes(catalog, monkeypatch):
    from wenyi_desktop.main import DesktopServices

    async def run():
        pid = project()
        hub = ProgressHub(catalog, asyncio.get_running_loop())
        services = DesktopServices(catalog)
        services.runtime = cast(LocalRuntime, SimpleNamespace(hub=hub))
        tasks = []
        drained = []
        create_task = asyncio.create_task

        def track(coro, **kwargs):
            async def child():
                try:
                    return await coro
                finally:
                    await asyncio.sleep(0)
                    drained.append(True)

            task = create_task(child(), **kwargs)
            tasks.append(task)
            return task

        monkeypatch.setattr(asyncio, "create_task", track)

        async def send_json(payload):
            assert payload["kind"] == "snapshot"

        with anyio.CancelScope() as scope:

            async def receive():
                # TestClient closes its owning AnyIO scope while relay children run.
                scope.cancel()
                await asyncio.Future()

            await services.relay(SimpleNamespace(send_json=send_json, receive=receive), pid)
        assert tasks and all(task.done() for task in tasks)
        assert len(drained) == len(tasks)
        assert hub._subscribers == {}

    anyio.run(run)


def test_workflow_cached_progress_rejects_other_project_and_old_run(desktop):
    client, backend, _ = desktop
    pid, store = initialize(backend)
    job = current_context().repository.create_job(
        pid, "translation", "latest-run", run_id="latest-run"
    )
    current_context().repository.set_job_status(job, "done")
    payload = {
        "kind": "translation",
        "project_id": pid,
        "run_id": "latest-run",
        "done": 1,
        "total": 2,
        "label": "progress.stage.reviewRound:2",
        "payload": {"label_kind": "text"},
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    services = client.app.state.backend.telemetry
    hub = services.connect()
    key = f"project:{pid}:progress"
    url = f"/projects/{pid}/workflow"
    for invalid in ({**payload, "project_id": "other"}, {**payload, "run_id": "older"}):
        hub.set(key, json.dumps(invalid), ex=60)
        assert client.get(url).json()["progress"] is None
    hub.set(key, json.dumps(payload), ex=60)
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.json()["progress"] == payload
    client.portal.call(hub.flush)
    assert backend.load_progress(pid) == payload
    client.portal.call(services.runtime.stop)

    async def restart():
        services.runtime = LocalRuntime(backend, client.app.state.backend)
        await services.runtime.start()

    client.portal.call(restart)
    try:
        assert services.connect().get(key) is None
        assert client.get(url).json()["progress"] == payload
    finally:
        client.portal.call(services.runtime.stop)
    store.close()


def test_dispatcher_keeps_a_cancelled_checkpoint_writer_owned(catalog):
    pid, initial = initialize(catalog)
    initial.close()
    release = threading.Event()

    async def scenario():
        started = asyncio.Event()
        loop = asyncio.get_running_loop()

        def operation():
            with closing(catalog.storage_for(pid)) as storage, storage.lock():
                loop.call_soon_threadsafe(started.set)
                assert release.wait(10)
                storage.write_artifact("checkpoint.json", {"saved": True})

        task = asyncio.create_task(local_runtime.run_workflow_sync(operation))
        try:
            await asyncio.wait_for(started.wait(), 5)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.wait((task,), timeout=0.05)
            assert not task.done()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 5)

    asyncio.run(scenario())
    with closing(catalog.storage_for(pid)) as store, store.lock(blocking=False):
        assert store.read_artifact("checkpoint.json") == {"saved": True}


@pytest.mark.parametrize("timed_out", [False, True])
def test_cancelled_shutdown_retains_workspace_until_checkpoint_writer_exits(
    catalog, monkeypatch, timed_out
):
    from fastapi import HTTPException
    from wenyi_backend.errors import ApiError
    from wenyi_backend.execution import bindings, runner
    from wenyi_backend.project_service import project_write
    from wenyi_desktop.updates import UpdateGuard

    monkeypatch.setattr(runner, "CANCEL_DRAIN_WARNING_SECONDS", 0.02)

    async def scenario():
        context = current_context()
        runtime = LocalRuntime(catalog, context)
        services = context.telemetry
        assert isinstance(services, DesktopServices)
        services.runtime = runtime
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        draining = asyncio.Event()
        release = threading.Event()
        pid, initial = initialize(catalog)
        initial.close()
        catalog.set_project_status(pid, "translating")

        def operation(request, storage, progress, bind_client, **kwargs):
            loop.call_soon_threadsafe(started.set)
            assert release.wait(10)
            storage.write_artifact("checkpoint.json", {"saved": True})
            progress(1, 1, "checkpoint saved")
            pytest.fail("The workflow did not observe cancellation")

        monkeypatch.setattr(bindings, "run_operation", operation)
        monkeypatch.setattr(runner.log, "warning", lambda *args, **kw: draining.set())
        if timed_out:
            run_job = runtime._run_job

            async def deadline(name, values, run_id, timeout):
                await run_job(name, values, run_id, timeout=1)

            monkeypatch.setattr(runtime, "_run_job", deadline)
        await runtime.start()
        shutdown = None
        try:
            enqueue(runtime, pid, "checkpoint")
            await asyncio.wait_for(started.wait(), 5)
            if timed_out:
                await asyncio.wait_for(draining.wait(), 5)
                assert runtime.accepting
                guard = UpdateGuard(services)
                with pytest.raises(HTTPException) as update:
                    await guard.prepare()
                assert update.value.status_code == 409
                assert not guard.closed
                with (
                    pytest.raises(ApiError) as conflict,
                    project_write(pid, catalog, catalog.storage_for),
                ):
                    pytest.fail("A conflicting start/edit acquired the project")
                assert conflict.value.status == 409
            shutdown = asyncio.create_task(runtime.stop())
            await asyncio.sleep(0)  # Let shutdown close admission even if draining is already set.
            await asyncio.wait_for(draining.wait(), 5)
            shutdown.cancel()
            await asyncio.sleep(0)
            assert not shutdown.done()
            assert not runtime.idle
            assert not runtime.accepting
            assert catalog.get_job_by_arq_id("checkpoint")["status"] == "running"
            assert catalog.catalog_project(pid)["status"] == "translating"
            second = LocalRuntime(catalog, context)
            with pytest.raises(RuntimeError, match="already open"):
                await second.start()
        finally:
            release.set()
            if shutdown is not None:
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(shutdown, 5)
            await asyncio.wait_for(runtime.stop(), 5)
            services.runtime = None

        assert runtime.idle
        assert catalog.get_job_by_arq_id("checkpoint")["status"] == "paused"
        with closing(catalog.storage_for(pid)) as store, store.lock(blocking=False):
            assert store.read_artifact("checkpoint.json") == {"saved": True}

    asyncio.run(scenario())

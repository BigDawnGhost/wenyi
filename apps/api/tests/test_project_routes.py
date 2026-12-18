"""Real PostgreSQL API/worker contracts, with deterministic offline model responses."""

from __future__ import annotations

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from types import SimpleNamespace

import pytest
from api_test_support import new_project
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout
from type_helpers import must
from wenyi_api import dal, export_retention
from wenyi_api.adapters import postgres_repository
from wenyi_api.main import create_app
from wenyi_api.workers import recovery
from wenyi_backend.context import current_context
from wenyi_backend.execution.bindings import build_config_for
from wenyi_backend.routers import dependencies as job_service
from wenyi_backend.routers.dependencies import storage_for
from wenyi_backend.workers import tasks
from wenyi_backend.workers.signing import SIGNATURE_FIELD, sign_task


def test_creation_requires_an_uploaded_source(api):
    client, queue = api
    before = dal.list_projects()
    response = client.post("/projects", json={"name": "Book"})
    assert response.status_code == 422
    assert dal.list_projects() == before
    assert queue == []


@pytest.mark.parametrize("prepare", [False, True])
def test_creation_uploads_source_and_runs_selected_setup(api, prepare):
    client, queue = api
    response = client.post(
        "/projects",
        data={"project": json.dumps({"name": "Book", "source_lang": "en", "prepare": prepare})},
        files={"file": ("book.html", b"<h1>Chapter One</h1><p>A book begins.</p>")},
    )
    assert response.status_code == 201, response.text
    project = response.json()
    pid = project["id"]
    assert project["status"] == ("preparing" if prepare else "parsing")
    assert project["source_meta"]["original_filename"] == "book.html"
    assert queue[0][0] == ("run_prepare" if prepare else "run_parse")
    assert must(dal.get_project(pid))["source_sha256"]
    execute_next(api)
    assert client.get(f"/projects/{pid}/preview").status_code == 200
    assert client.get(f"/projects/{pid}").json()["status"] == (
        "prepared" if prepare else "uploaded"
    )
    assert all(ch["status"] != "done" for ch in dal.chapter_summaries(pid))
    detail = client.get(f"/projects/{pid}").json()
    chapters = client.get(f"/projects/{pid}/chapters").json()
    assert detail["chapter_count"] == len(chapters) > 0
    assert detail["initialized"] is prepare
    for chapter in chapters:
        for route in ("chapters", "review"):
            response = client.get(f"/projects/{pid}/{route}/{chapter['index']}")
            assert response.status_code == 200, response.text
            assert all(segment["target"] is None for segment in response.json()["segments"])
    if not prepare:
        assert dal.chapter_summaries(pid) == [], "Parsing must not initialize formal chapters"
        ci = chapters[0]["index"]
        response = client.put(
            f"/projects/{pid}/review/{ci}/segments/0",
            json={"target": "Must remain read-only", "expected_target": None},
        )
        assert response.status_code == 409


@pytest.mark.parametrize(
    "metadata,filename,content",
    [
        ({"name": "Book"}, "book.txt", b""),
        ({"name": "Book"}, "book.exe", b"contents"),
        ({"name": "  "}, "book.txt", b"contents"),
        ({"name": "Book", "source_lang": "en", "target_lang": "en"}, "book.txt", b"text"),
        ({"name": "Book", "target_lang": "invalid"}, "book.txt", b"text"),
    ],
)
def test_invalid_creation_never_publishes_a_project(api, metadata, filename, content, tmp_path):
    client, queue = api
    before = dal.list_projects()
    response = client.post(
        "/projects", data={"project": json.dumps(metadata)}, files={"file": (filename, content)}
    )
    assert response.status_code == 422, response.text
    assert dal.list_projects() == before
    assert queue == []
    assert not list((tmp_path / "data").rglob("source-*"))


def test_creation_queue_failure_keeps_source_and_resumes_preparation(api, monkeypatch):
    client, queue = api
    before = dal.list_projects()
    actual_enqueue = job_service.enqueue

    async def fail(*args, **kwargs):
        raise ConnectionError("redis offline")

    monkeypatch.setattr(job_service, "enqueue", fail)
    response = client.post(
        "/projects",
        data={"project": json.dumps({"name": "Book", "prepare": True})},
        files={"file": ("book.html", b"<h1>Chapter One</h1><p>The story begins.</p>")},
    )
    assert response.status_code == 201, response.text
    project = response.json()
    pid = project["id"]
    assert project["status"] == "error" and project["error"]
    assert project["source_meta"]["original_filename"] == "book.html"
    assert len(dal.list_projects()) == len(before) + 1 and queue == []
    monkeypatch.setattr(job_service, "enqueue", actual_enqueue)
    assert client.post(f"/projects/{pid}/resume").json()["kind"] == "prepare"
    execute_next(api)
    assert client.get(f"/projects/{pid}").json()["status"] == "prepared"
    assert client.get(f"/projects/{pid}/preview").status_code == 200


def test_creation_database_failure_removes_its_uploaded_file(api, monkeypatch, tmp_path):
    client, queue = api
    before = dal.list_projects()

    def fail(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(current_context().repository, "create_project", fail)
    with pytest.raises(RuntimeError, match="database unavailable"):
        client.post(
            "/projects",
            data={"project": json.dumps({"name": "Book"})},
            files={"file": ("book.txt", b"A book begins.")},
        )
    assert dal.list_projects() == before and queue == []
    assert not list((tmp_path / "data").rglob("source-*"))


def test_interrupted_upload_removes_partial_source(api, monkeypatch, tmp_path):
    from io import BytesIO

    from fastapi import UploadFile
    from wenyi_backend.source_upload import save_source

    before = dal.list_projects()
    file = UploadFile(file=BytesIO(b"first block"), filename="book.txt")
    reads = 0

    async def interrupted_read(size):
        nonlocal reads
        reads += 1
        if reads > 1:
            raise OSError("upload interrupted")
        return b"first block"

    monkeypatch.setattr(file, "read", interrupted_read)
    with pytest.raises(OSError, match="upload interrupted"):
        asyncio.run(save_source("partial-upload", file))
    assert not list((tmp_path / "data").rglob("source-*"))
    assert dal.list_projects() == before


def test_creation_saves_pdf_parser_before_queueing(api):
    client, queue = api
    response = client.post(
        "/projects",
        data={"project": json.dumps({"name": "PDF", "pdf_backend": "babeldoc"})},
        files={"file": ("book.pdf", b"%PDF-test-fixture")},
    )
    assert response.status_code == 201, response.text
    project = must(dal.get_project(response.json()["id"]))
    assert project["config"]["pipeline"]["pdf_backend"] == "babeldoc"
    run_id = queue[0][1]["run_id"]
    assert (
        build_config_for(current_context(), project["id"], run_id).pipeline.pdf_backend
        == "babeldoc"
    )


def test_creation_freezes_project_precision_before_queueing(api):
    client, queue = api
    response = client.post(
        "/projects",
        data={"project": json.dumps({"name": "Book", "translation_mode": "three_draft_synthesis"})},
        files={"file": ("book.txt", b"A fictional traveler crossed a bridge.")},
    )
    assert response.status_code == 201, response.text
    pid = response.json()["id"]
    pipeline = must(dal.get_project(pid))["config"]["pipeline"]
    assert pipeline["translation_mode"] == "three_draft_synthesis"
    assert "precision_concurrency" not in pipeline
    assert pipeline["polish"] is True
    snapshot = build_config_for(current_context(), pid, queue[0][1]["run_id"]).pipeline
    assert snapshot.translation_mode == "three_draft_synthesis"
    assert "precision_concurrency" not in snapshot.model_dump()
    assert snapshot.polish is True
    globals = client.get("/settings").json()["effective"]["pipeline"]
    assert "translation_mode" not in globals and "precision_concurrency" not in globals


def execute_next(api):
    _, queue = api
    name, params = queue.pop(0)
    params.pop("_job_id")
    payload = dict(params)
    payload[SIGNATURE_FIELD] = sign_task(name, payload, current_context().api_token)
    asyncio.run(getattr(tasks, name)({"backend": current_context()}, **payload))


def upload(api, pid, filename="book.html", data=None):
    client, _ = api
    data = (
        data
        or b"<html><body><h1>Chapter One</h1><p>The book begins.</p><h1>Chapter Two</h1><p>The story continues.</p></body></html>"
    )
    response = client.post(f"/projects/{pid}/upload", files={"file": (filename, data)})
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == "parse"
    assert client.get(f"/projects/{pid}/preview").status_code == 409
    execute_next(api)
    assert client.get(f"/projects/{pid}/preview").status_code == 200


def test_full_web_book_workflow_and_independent_export(api):
    client, _ = api
    pid = new_project(api)
    upload(api, pid)
    config = client.get(f"/projects/{pid}/config").json()
    assert config["effective"]["pipeline"]["review_autofix"]
    assert client.post(f"/projects/{pid}/prepare").status_code == 200
    assert client.put(f"/projects/{pid}/config", json={"yaml": config["yaml"]}).status_code == 409
    execute_next(api)
    assert client.get(f"/projects/{pid}").json()["status"] == "prepared"
    assert client.post(f"/projects/{pid}/translate").status_code == 200
    execute_next(api)
    project = client.get(f"/projects/{pid}").json()
    assert project["status"] == "done" and project["done_chapters"] == 2
    reviews = client.get(f"/projects/{pid}/review/runs").json()
    assert reviews and reviews[0]["status"] == "completed"
    assert client.get(f"/projects/{pid}/stats").json()["usage"]["totals"]["calls"] > 0
    # Export remains available while a workflow owns the project's write status.
    dal.set_project_status(pid, "translating")
    response = client.post(f"/projects/{pid}/exports", json={"format": "docx", "bilingual": True})
    assert response.status_code == 200, response.text
    execute_next(api)
    assert must(dal.get_project(pid))["status"] == "translating"
    eid = response.json()["export_id"]
    download = client.get(f"/projects/{pid}/exports/{eid}/download")
    assert download.status_code == 200 and download.content.startswith(b"PK")
    assert client.post(f"/projects/{pid}/qa").status_code == 404
    other = new_project(api)
    assert client.get(f"/projects/{other}/exports/{eid}/download").status_code == 404


@pytest.mark.parametrize(
    "yaml",
    [
        "language: []",
        "pipeline: null",
        "llm: {routes: null}",
        "llm: {models: []}",
        "pipeline: {consistency_qa: true}",
        "paths: {state_dir: /tmp/x}",
    ],
)
def test_config_errors_return_422(api, yaml):
    client, _ = api
    pid = new_project(api)
    response = client.post(f"/projects/{pid}/config/validate", json={"yaml": yaml})
    assert response.status_code == 422, response.text


def test_queue_failure_and_retry_preserve_original_task_kind(api, monkeypatch):
    client, queue = api
    pid = new_project(api)
    upload(api, pid)
    actual_enqueue = job_service.enqueue

    async def fail(*args, **kwargs):
        raise ConnectionError("redis offline")

    monkeypatch.setattr(job_service, "enqueue", fail)
    assert client.post(f"/projects/{pid}/prepare").status_code == 503
    assert must(dal.get_project(pid))["status"] == "uploaded"
    monkeypatch.setattr(job_service, "enqueue", actual_enqueue)
    response = client.post(f"/projects/{pid}/resume")
    assert response.status_code == 200 and response.json()["kind"] == "prepare"
    assert "config_snapshot" not in queue[0][1]
    execute_next(api)
    assert must(dal.get_project(pid))["status"] == "prepared"


def test_pause_and_resume_parse_preserves_job_identity(api):
    client, _ = api
    pid = new_project(api)
    response = client.post(
        f"/projects/{pid}/upload", files={"file": ("book.txt", b"A little book.")}
    )
    run_id = response.json()["job_id"]
    assert client.post(f"/projects/{pid}/pause").status_code == 200
    # No worker slot is free. Cancelling an unclaimed run must not require delivery.
    assert must(dal.get_project(pid))["status"] == "paused"
    assert must(dal.get_job_by_arq_id(run_id))["status"] == "paused"
    assert client.get(f"/projects/{pid}").json()["error"] is None
    assert must(dal.get_job_by_arq_id(run_id))["error"] is None
    response = client.post(f"/projects/{pid}/resume")
    assert response.status_code == 200 and response.json()["kind"] == "parse"
    execute_next(api)  # Late delivery of the cancelled run cannot claim the new run.
    assert must(dal.get_job_by_arq_id(response.json()["job_id"]))["status"] == "queued"
    execute_next(api)
    assert must(dal.get_project(pid))["status"] == "uploaded"


def test_source_identity_and_config_snapshot(api):
    client, _ = api
    pid = new_project(api)
    upload(api, pid)
    response = client.post(f"/projects/{pid}/prepare")
    run_id = response.json()["job_id"]
    dal.set_project_config(pid, {"llm": {"preset": "deepseek"}})
    assert build_config_for(current_context(), pid, run_id).llm.preset == "fake"
    execute_next(api)
    assert storage_for(pid).exists()
    assert (
        client.post(
            f"/projects/{pid}/upload", files={"file": ("replacement.txt", b"Replacement")}
        ).status_code
        == 409
    )


def test_live_redis_queue_executes_persisted_parse_job(api, monkeypatch):
    import os
    import uuid

    from arq import create_pool
    from arq.connections import RedisSettings
    from arq.worker import Worker
    from psycopg.conninfo import make_conninfo
    from wenyi_api.adapters import create_context
    from wenyi_api.workers import workflow_supervisor

    redis_url = os.environ.get("WENYI_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set WENYI_TEST_REDIS_URL to run a real Arq queue")
    queue_name = "wenyi:test:" + uuid.uuid4().hex
    from wenyi_api import queue

    monkeypatch.setattr(queue, "WORKFLOW_QUEUE", queue_name)

    async def enqueue(name, **kwargs):
        return await queue.enqueue(redis_url, name, current_context().api_token, **kwargs)

    monkeypatch.setattr(job_service, "enqueue", enqueue)
    client, _ = api
    pid = new_project(api)
    response = client.post(
        f"/projects/{pid}/upload", files={"file": ("story.txt", b"A new story.")}
    )
    assert response.status_code == 200, response.text

    repository = postgres_repository(current_context())
    with repository.pool.connection() as connection:
        search_path = must(connection.execute("SHOW search_path").fetchone())[0]
    config = replace(
        repository.settings,
        database_url=make_conninfo(
            os.environ["WENYI_TEST_DATABASE_URL"], options=f"-c search_path={search_path}"
        ),
    )
    context = create_context(config)
    postgres_repository(context)._pool = repository.pool
    context = replace(context, run_workflow_process=workflow_supervisor(context))

    async def consume():
        redis = await create_pool(RedisSettings.from_dsn(redis_url))
        worker = Worker(
            functions=[tasks.run_parse],
            redis_pool=redis,
            queue_name=queue_name,
            burst=True,
            handle_signals=False,
            poll_delay=0.01,
            ctx={"backend": context},
        )
        try:
            await worker.async_run()
            assert worker.jobs_complete == 1 and worker.jobs_failed == 0
        finally:
            await worker.close()

    asyncio.run(consume())
    assert must(dal.get_job_by_arq_id(response.json()["job_id"]))["status"] == "done"
    assert client.get(f"/projects/{pid}/preview").status_code == 200


def test_dead_worker_status_can_resume_without_waiting_for_redis_ttl(api):
    from wenyi_api.workers.recovery import recover_jobs

    client, _ = api
    pid = new_project(api)
    upload(api, pid)
    response = client.post(f"/projects/{pid}/prepare")
    job = must(dal.get_job_by_arq_id(response.json()["job_id"]))
    dal.set_job_status(job["id"], "running")
    with postgres_repository(current_context()).pool.connection() as conn:
        conn.execute(
            "UPDATE jobs SET updated_at=now()-interval '3 minutes' WHERE id=%s", (job["id"],)
        )
    # No live thread owns the project's advisory lock, even though DB says running.
    asyncio.run(recover_jobs({"redis": None}))
    assert must(dal.get_project(pid))["status"] == "paused"
    assert must(dal.latest_resumable_job(pid))["kind"] == "prepare"


def test_http_download_and_websocket_require_token(api, monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    client, _ = api
    pid = new_project(api)
    secured = replace(current_context(), api_token="test-access-token")
    secured_client = TestClient(create_app(context=secured))
    assert secured_client.get(f"/projects/{pid}/exports/123/download").status_code == 401
    assert (
        secured_client.get(
            f"/projects/{pid}", headers={"Authorization": "Bearer test-access-token"}
        ).status_code
        == 200
    )
    with secured_client.websocket_connect(f"/ws/projects/{pid}/progress") as connection:
        connection.send_json({"token": "wrong"})
        with pytest.raises(WebSocketDisconnect) as raised:
            connection.receive_json()
        assert raised.value.code == 1008
    with secured_client.websocket_connect(f"/ws/projects/{pid}/progress") as connection:
        connection.send_json({"token": "caf\u00e9"})
        with pytest.raises(WebSocketDisconnect) as raised:
            connection.receive_json()
        assert raised.value.code == 1008
    secured_client.close()


def test_websocket_skips_token_check_when_require_token_disabled(api):
    from starlette.websockets import WebSocketDisconnect

    client, _ = api
    pid = new_project(api)
    open_context = replace(current_context(), api_token="test-access-token", require_token=False)

    async def local_relay(websocket, project_id):
        # Serve the socket until the client hangs up; no token was required.
        await websocket.receive()
        await websocket.close(code=1000)

    open_context = replace(open_context, telemetry=SimpleNamespace(relay=local_relay))
    open_client = TestClient(create_app(context=open_context))
    with open_client.websocket_connect(f"/ws/projects/{pid}/progress") as connection:
        connection.send_json({"token": "wrong"})
        connection.close()
        with pytest.raises(WebSocketDisconnect) as raised:
            connection.receive_json()
        assert raised.value.code != 1008
    open_client.close()


def test_duplicate_export_requests_share_one_task(api):
    client, queue = api
    pid = new_project(api)
    upload(api, pid)
    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [
            executor.submit(client.post, f"/projects/{pid}/exports", json={"format": "txt"})
            for _ in range(2)
        ]
        first, second = [request.result() for request in requests]
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json() == {
        "job_id": first.json()["job_id"],
        "project_id": pid,
        "kind": "export",
        "export_id": first.json()["export_id"],
    }
    assert [name for name, _ in queue if name == "run_export"] == ["run_export"]
    export_jobs = [row for row in dal.list_jobs(pid) if row["kind"] == "export"]
    assert len(export_jobs) == 1
    # A finished export no longer deduplicates: a new request gets a fresh task.
    dal.set_job_status(export_jobs[0]["id"], "done")
    dal.set_export_status(first.json()["export_id"], "done")
    third = client.post(f"/projects/{pid}/exports", json={"format": "txt"})
    assert third.status_code == 200, third.text
    assert third.json()["export_id"] != first.json()["export_id"]
    assert [name for name, _ in queue if name == "run_export"] == ["run_export", "run_export"]


def test_export_after_edit_does_not_reuse_a_running_snapshot(api, monkeypatch):
    from wenyi_core.formats.assemble import writer

    client, _ = api
    pid = new_project(api)
    upload(api, pid, filename="book.txt", data=b"One source paragraph.")
    client.post(f"/projects/{pid}/prepare").raise_for_status()
    execute_next(api)
    endpoint = f"/projects/{pid}/exports"
    segment = f"/projects/{pid}/review/0/segments/0"

    def edit(before, after):
        client.put(segment, json={"expected_target": before, "target": after}).raise_for_status()

    def submit():
        response = client.post(endpoint, json={"format": "txt"})
        response.raise_for_status()
        return response.json()["export_id"]

    def download(eid):
        response = client.get(f"{endpoint}/{eid}/download")
        response.raise_for_status()
        return response.text

    rendering, release = threading.Event(), threading.Event()
    render = writer.assemble

    def hold_snapshot(*args, **kwargs):
        rendering.set()
        assert release.wait(10)
        return render(*args, **kwargs)

    edit(None, "First edition")
    first = submit()
    with monkeypatch.context() as patch, ThreadPoolExecutor(1) as pool:
        patch.setattr(writer, "assemble", hold_snapshot)
        worker = pool.submit(copy_context().run, execute_next, api)
        try:
            assert rendering.wait(10)
            edit("First edition", "Corrected edition")
            second = submit()
        finally:
            release.set()
        worker.result(timeout=10)
    assert second != first
    execute_next(api)
    assert "First edition" in download(first)
    assert "Corrected edition" in download(second)


def test_export_admission_distinguishes_options_config_and_source(api, monkeypatch):
    client, queue = api
    pid = new_project(api)
    upload(api, pid)
    endpoint = f"/projects/{pid}/exports"

    def unavailable(*args):
        pytest.fail("Export admission must return the dispatch identity without another job read")

    monkeypatch.setattr(current_context().repository, "get_job", unavailable)

    def submit(**options):
        response = client.post(endpoint, json={"format": "epub", **options})
        assert response.status_code == 200, response.text
        return response.json()

    original = submit()
    bilingual = submit(bilingual=True)
    ordered = submit(bilingual=True, order="source_first")
    styled = submit(bilingual=True, preserve_source_style=True)
    no_about = submit(about_page=False)
    assert submit(bilingual=True) == bilingual

    dal.set_project_config(pid, {"pipeline": {"babeldoc_timeout": 80}})
    # The parse cache is also configuration-bound. Reparse the same upload
    # with the new config without changing its SHA-256 or pending export jobs.
    asyncio.run(job_service.start_job(pid, "parse"))
    queue.insert(0, queue.pop())
    execute_next(api)
    changed_config = submit()
    assert submit() == changed_config

    # Finish the second parse before admitting another export; leave the prior
    # exports queued, so source identity alone must distinguish these requests.
    pending = queue[:]
    queue.clear()
    upload(api, pid, data=b"<h1>Chapter One</h1><p>The replacement book begins.</p>")
    queue.extend(pending)
    changed_source = submit()
    results = [original, bilingual, ordered, styled, no_about, changed_config, changed_source]
    assert len({row["export_id"] for row in results}) == len(results)
    assert [payload["run_id"] for _, payload in queue] == [row["job_id"] for row in results]
    assert queue[0][1]["parsed_source_sha256"] == queue[-2][1]["parsed_source_sha256"]
    assert queue[-1][1]["parsed_source_sha256"] != queue[-2][1]["parsed_source_sha256"]


def test_export_cleanup_pool_timeout_preserves_success_and_can_be_retried(api, monkeypatch):
    client, queue = api
    pid = new_project(api)
    upload(api, pid)
    endpoint = f"/projects/{pid}/exports"
    for _ in range(5):
        response = client.post(endpoint, json={"format": "txt"})
        assert response.status_code == 200, response.text
        execute_next(api)
    evicted = client.get(endpoint).json()[-1]
    old_file = export_retention.export_path(current_context().data_dir, pid, evicted["path"])
    assert old_file is not None

    response = client.post(endpoint, json={"format": "txt"})
    assert response.status_code == 200, response.text
    run = response.json()
    payload = dict(queue[0][1])
    status_at_cleanup = []

    def exhausted(*args, **kwargs):
        status_at_cleanup.append(must(dal.get_job_by_arq_id(run["job_id"]))["status"])
        raise PoolTimeout("No free connection for retention cleanup")

    with monkeypatch.context() as patch:
        patch.setattr(export_retention, "export_history_session_lock", exhausted)
        execute_next(api)
    assert status_at_cleanup == ["done"]
    assert must(dal.get_job_by_arq_id(run["job_id"]))["status"] == "done"
    assert client.get(f"{endpoint}/{run['export_id']}/download").status_code == 200
    assert client.get(f"{endpoint}/{evicted['id']}/download").status_code == 404
    assert old_file.is_file()

    # With no new publication, maintenance must recover the committed cleanup
    # record. Duplicate queue delivery must not render again.
    asyncio.run(recovery.recover_jobs({"redis": None}))
    assert not old_file.exists()
    assert len(client.get(endpoint).json()) == 5

    def unexpected_render(*args, **kwargs):
        pytest.fail("A duplicate delivery must not render a published export again")

    from wenyi_backend.execution import bindings

    monkeypatch.setattr(bindings, "render_export", unexpected_render)
    queue.append(("run_export", payload))
    execute_next(api)
    assert must(dal.get_job_by_arq_id(run["job_id"]))["status"] == "done"


def test_start_job_reuses_in_flight_task_of_same_kind(api, monkeypatch):
    client, queue = api
    pid = new_project(api)
    upload(api, pid)
    parse_job = must(dal.latest_workflow_job(pid))
    dal.set_job_status(parse_job["id"], "paused")
    dal.set_project_status(pid, "paused")
    in_flight = dal.create_job(pid, "parse", "resumed-parse", run_id="resumed-run")
    dal.create_job(pid, "parse", "finished", run_id="finished", status="done")
    dal.create_job(pid, "export", "export-delivery", run_id="unrelated")
    monkeypatch.setattr(
        current_context().repository, "list_jobs", lambda _: pytest.fail("read full job history")
    )
    result = asyncio.run(job_service.start_job(pid, "parse"))
    assert result == {"job_id": "resumed-run", "project_id": pid, "kind": "parse"}
    assert [name for name, _ in queue if name == "run_parse"] == []
    resumed = must(dal.get_job(in_flight))
    assert resumed["run_id"] == "resumed-run" and resumed["status"] == "queued"


def test_concurrent_resume_dispatches_exactly_one_task(api):
    client, queue = api
    pid = new_project(api)
    upload(api, pid)
    parse_job = must(dal.latest_workflow_job(pid))
    dal.set_job_status(parse_job["id"], "paused")
    dal.set_project_status(pid, "paused")
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: client.post(f"/projects/{pid}/resume"), range(4)))
    assert sum(response.status_code == 200 for response in responses) >= 1
    assert all(response.status_code in (200, 409) for response in responses)
    assert [name for name, _ in queue if name == "run_parse"].count("run_parse") == 1
    parse_jobs = [row for row in dal.list_jobs(pid) if row["kind"] == "parse"]
    assert len(parse_jobs) == 2  # the upload's parse plus exactly one resumed task

"""Render snapshots separately from locked export claim, publication and terminal state."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ..context import BackendStorage
from ..ports.exports import ExportExecutionStore, persisted_export_id
from ..ports.jobs import JobRepository
from .contracts import ExportRequest
from .operations import OperationServices


@dataclass(frozen=True)
class ExportDependencies:
    jobs: JobRepository
    storage_for: Callable[[str], BackendStorage]
    render: Callable[[ExportRequest], str]
    exports: ExportExecutionStore


def render_export(
    pid: str,
    *,
    export_id: int,
    fmt: str,
    services: OperationServices,
    storage_for: Callable[[str], BackendStorage],
    run_id: str | None = None,
    parsed_source_sha256: str | None = None,
    bilingual: bool = False,
    order: Literal["target_first", "source_first"] = "target_first",
    about_page: bool = True,
    preserve_source_style: bool = False,
) -> str:
    """Return a complete private output; only the coordinator may publish it."""
    from wenyi_core import BookExport
    from wenyi_core.pipeline.prepare.input_preparation import load_parsed_document
    from wenyi_core.storage.language_policies import persist_plan
    from wenyi_core.storage.run_store import ExportSnapshotStore, source_sha256

    from ..export_plan import export_filename

    with closing(storage_for(pid)) as storage:
        source = services.source_for(pid)
        source_digest = source_sha256(source)
        config = services.config_for(pid, run_id)
        project = services.projects.get_project(pid)
        if project is None:
            raise ValueError(f"Project not found: {pid}")
        out_dir = Path(services.exports_dir(pid)) / str(export_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = str(out_dir / export_filename(project, config.target_lang, fmt, bilingual))
        if parsed_source_sha256 is None:
            snapshot = storage.create_export_snapshot(actual_sha256=source_digest)
        else:
            if source_digest != parsed_source_sha256:
                raise ValueError("Source changed after export was requested")
            document = load_parsed_document(storage, source, config, actual_sha256=source_digest)
            if document is None:
                raise ValueError("The matching parsed source is no longer available; parse again")
            snapshot = ExportSnapshotStore.from_parsed_document(
                storage.run_dir, document, source_digest
            )
            del document
        with storage.assemble_lock():
            edition = BookExport(
                snapshot,
                source,
                format=fmt,
                bilingual=bilingual,
                source_first=order == "source_first",
                preserve_source_style=preserve_source_style,
                about_page=about_page,
            )
            persist_plan(storage, edition.policy)
            edition.write(out_path, pdf_timeout=config.pipeline.babeldoc_timeout)
        if source_sha256(source) != source_digest:
            raise ValueError("Source changed during export; ensure the file is stable and retry")
        return out_path


def execute(request: ExportRequest, dependencies: ExportDependencies) -> int:
    pid, export_id = request.project_id, request.export_id
    with closing(dependencies.storage_for(pid)) as storage, storage.export_lock(export_id):
        job_id = None
        if request.run_id:
            job = _matching_job(request, dependencies)
            if job is None or job["status"] != "queued":
                return export_id
            job_id = job["id"]
        if not dependencies.exports.claim_export(pid, export_id, job_id=job_id):
            return export_id
        try:
            output = dependencies.render(request)
            dependencies.exports.publish_export(pid, export_id, output, job_id=job_id)
            return export_id
        except BaseException as error:
            # Native render panics arrive as BaseException subclasses; record the
            # failure states under the export lock before re-raising.
            dependencies.exports.fail_export(pid, export_id, str(error), job_id=job_id)
            raise


def _matching_job(request: ExportRequest, dependencies: ExportDependencies) -> dict | None:
    job = dependencies.jobs.get_job_by_arq_id(request.run_id) if request.run_id else None
    if (
        job
        and job["kind"] == "export"
        and job["project_id"] == request.project_id
        and persisted_export_id(job["params"]) == request.export_id
    ):
        return job
    return None


async def run(request: ExportRequest, dependencies: ExportDependencies) -> int:
    # Before acquiring the lock this delivery owns nothing. Leave unclaimed jobs
    # for redelivery or locked orphan recovery rather than failing another writer.
    task = asyncio.create_task(asyncio.to_thread(execute, request, dependencies))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # A snapshot render must finish publication before its worker slot is released.
        await asyncio.shield(task)
        raise

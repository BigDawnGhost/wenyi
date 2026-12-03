"""Capabilities, project settings and explicit model tools."""

from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

import yaml
from fastapi import APIRouter
from wenyi_core.i18n.languages import label, supported_languages
from wenyi_core.llm.operations import OPERATIONS, configured_operations
from wenyi_core.llm.registry import PROVIDERS
from wenyi_core.llm.routing import resolve_routes

from ..config_documents import project_document
from ..context import current_context
from ..errors import INVALID_CONFIGURATION, ApiError
from ..global_settings import load_settings, registry_guard
from ..ports.projects import RUNNING_PROJECT_STATUSES
from ..project_service import config_document, config_response, parse_project_yaml
from ..schemas import (
    Capabilities,
    ConfigInput,
    ModelCheckRequest,
    ModelCheckResult,
    ProjectConfigOut,
    ProjectStats,
    WorkflowOut,
)
from .dependencies import effective_config, project_write, require_project, storage_for

router = APIRouter(tags=["configuration"])


@router.get("/capabilities", response_model=Capabilities)
def capabilities() -> dict:
    return {
        "languages": [{"code": code, "name": label(code)} for code in supported_languages()],
        "input_formats": ["epub", "fb2", "txt", "markdown", "html", "pdf", "docx"],
        "output_formats": ["epub", "txt", "html", "markdown", "pdf", "docx"],
        "pdf": {"backends": ["mineru", "babeldoc"], "export_backends": ["babeldoc"]},
        "providers": list(PROVIDERS),
        "default_models": {
            kind: model.model for kind, spec in PROVIDERS.items() if (model := spec.preset_model())
        },
        "operations": [asdict(spec) for spec in OPERATIONS.values()],
    }


@router.get("/projects/{pid}/config", response_model=ProjectConfigOut)
def get_config(pid: str) -> dict:
    project = require_project(pid)
    try:
        return config_response(project, effective_config(project))
    except (ValueError, yaml.YAMLError) as error:
        raise ApiError(INVALID_CONFIGURATION, 422, str(error)) from error


@router.get("/projects/{pid}/config/defaults", response_model=ProjectConfigOut)
def project_defaults(pid: str) -> dict:
    project = require_project(pid)
    try:
        return config_response(project, effective_config(project, document={}))
    except (ValueError, yaml.YAMLError) as error:
        raise ApiError(INVALID_CONFIGURATION, 422, str(error)) from error


@router.post("/projects/{pid}/config/validate", response_model=ProjectConfigOut)
def validate_config(pid: str, body: ConfigInput) -> dict:
    project = require_project(pid)
    try:
        return config_response(
            project, effective_config(project, document=parse_project_yaml(body.yaml))
        )
    except (ValueError, yaml.YAMLError) as error:
        raise ApiError(INVALID_CONFIGURATION, 422, str(error)) from error


@router.put("/projects/{pid}/config", response_model=ProjectConfigOut)
def save_config(pid: str, body: ConfigInput) -> dict:
    with project_write(pid) as (project, _storage), registry_guard() as conn:
        try:
            config = effective_config(
                project,
                document=parse_project_yaml(body.yaml),
                defaults=load_settings(connection=conn).config,
            )
        except (ValueError, yaml.YAMLError) as error:
            raise ApiError(INVALID_CONFIGURATION, 422, str(error)) from error
        repository = current_context().repository
        repository.set_project_config(pid, project_document(config), connection=conn)
        # The project direction must also drive upload, list and worker dispatch.
        repository.set_project_languages(
            pid, config.source_lang, config.target_lang, connection=conn
        )
        return config_response(project, config)


@router.get("/projects/{pid}/models", response_model=list[dict])
def models(pid: str) -> list[dict]:
    try:
        config = effective_config(require_project(pid))
    except (ValueError, yaml.YAMLError) as error:
        raise ApiError(INVALID_CONFIGURATION, 422, str(error)) from None
    return [route.describe() for route in resolve_routes(config.llm).values()]


@router.post("/projects/{pid}/models/check", response_model=ModelCheckResult)
def check_models(pid: str, body: ModelCheckRequest) -> dict:
    try:
        config = effective_config(require_project(pid))
        operations = configured_operations(config, body.workflow)
        client = current_context().build_client(config)
        client.validate_credentials(operations)
        return {"valid": True, "operations": list(operations)}
    except (ValueError, RuntimeError) as error:
        raise ApiError(INVALID_CONFIGURATION, 422, str(error)) from error


@router.get("/projects/{pid}/stats", response_model=ProjectStats)
def project_stats(pid: str) -> dict:
    project = require_project(pid)
    if project.get("status") in RUNNING_PROJECT_STATUSES:
        job = current_context().repository.latest_workflow_job(pid)
        if job and job.get("status") == "running":
            try:
                live = current_context().telemetry.statistics_snapshot(pid, job)
                if live is not None:
                    return live
            except Exception:
                # Cached live telemetry is optional; canonical ledgers remain available.
                pass
    from wenyi_core.llm.usage import empty_usage

    with closing(storage_for(pid)) as store:
        usage = store.load_usage() or empty_usage()
        timing = store.read_artifact("timing.json") or {"runs": [], "total_seconds": 0}
    return {"usage": usage, "timing": timing}


def _progress_quiet(job: dict | None, progress: dict | None) -> bool:
    """Report silence, not loss of ownership. Statistics/socket heartbeats are not progress."""
    if not job or job["status"] != "running":
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=2)
    for stamp in ((progress or {}).get("updated_at"), job.get("updated_at")):
        if isinstance(stamp, str):
            try:
                return datetime.fromisoformat(stamp) <= cutoff
            except (TypeError, ValueError):
                continue
    return False


@router.get("/projects/{pid}/workflow", response_model=WorkflowOut)
def workflow(pid: str) -> dict:
    """Describe the latest workflow using its frozen configuration, not edited settings."""
    project = require_project(pid)
    repository = current_context().repository
    job = repository.latest_workflow_job(pid)
    params = (job or {}).get("params") or {}
    snapshot = params.get("config_snapshot")
    try:
        document = snapshot or config_document(effective_config(project))
    except (ValueError, yaml.YAMLError) as error:
        raise ApiError(INVALID_CONFIGURATION, 422, str(error)) from None
    pipeline = document.get("pipeline", {})
    kind = job["kind"] if job else "translation"
    stages = []

    def add(key, enabled=True):
        # The id is the label. Stage names are API identifiers that the client
        # translates; writing prose here fixed every deployment to the language
        # this file happens to be written in.
        stages.append({"id": key, "label": key, "enabled": bool(enabled)})

    if kind == "parse":
        add("parse")
    else:
        if kind != "review":
            add("prepare")
            add("book_understanding", pipeline.get("book_understanding"))
        if kind in {"translation", "chapter_translation"}:
            add("translation")
            add("polish", pipeline.get("polish"))
            add("annotation_alignment", pipeline.get("annotation_alignment"))
        if kind in {"translation", "review"}:
            review = kind == "review" or pipeline.get("review", False)
            autofix = params.get("autofix")
            if autofix is None:
                autofix = pipeline.get("review_autofix")
            add("review", review)
            add("review_autofix", review and autofix)
    progress = None
    if job:
        try:
            candidate = current_context().telemetry.progress_snapshot(pid)
            if (
                isinstance(candidate, dict)
                and candidate.get("run_id") == job.get("run_id")
                and candidate.get("project_id") == pid
            ):
                progress = candidate
        except Exception:
            # Progress is advisory: persisted job state remains available without Redis.
            pass
    return {
        "source": "snapshot" if snapshot else "config",
        "kind": kind,
        "status": job["status"] if job else "not_started",
        "run_id": job.get("run_id") if job else None,
        "review_id": repository.job_review_id(job["id"]) if job and job.get("id") else None,
        "stages": stages,
        "progress": progress,
        "progress_quiet": _progress_quiet(job, progress),
    }

"""Durable transitions for an export and its owning job."""

from dataclasses import dataclass
from typing import Protocol


class ExportExecutionStore(Protocol):
    """Conditional catalog transactions; the caller holds the per-export execution lock."""

    def claim_export(self, pid: str, export_id: int, *, job_id: int | None) -> bool: ...
    def fail_export(self, pid: str, export_id: int, error: str, *, job_id: int | None) -> bool:
        """Fail the owned, unfinished export and job, or complete a prior partial failure."""
        ...

    def publish_export(
        self, pid: str, export_id: int, output: str, *, job_id: int | None = None
    ) -> None:
        """Publish the export and complete its job in one catalog transaction."""
        ...


@dataclass(frozen=True)
class ExportTransition:
    status: str
    error: str | None
    update_job: bool


def persisted_export_id(params: object) -> int | None:
    value = params.get("export_id") if isinstance(params, dict) else None
    return value if type(value) is int and value > 0 else None


def export_transition(
    export_status: str,
    owners: list[tuple[int, str, str | None]],
    job_id: int | None,
    *,
    failure: str | None,
) -> ExportTransition | None:
    """Decide from rows read in the write transaction, never from the delivery alone."""
    if len(owners) > 1:
        return None
    owner_id, job_status, prior_error = owners[0] if owners else (None, None, None)
    if owner_id != job_id or export_status not in {"pending", "running"}:
        return None
    if failure is None:
        # A jobless caller can retry its own unfinished export once it owns the lock again.
        if job_id is None or (export_status == "pending" and job_status == "queued"):
            return ExportTransition("running", None, job_id is not None)
    elif job_id is None or job_status in {"queued", "running"}:
        return ExportTransition("error", failure, job_id is not None)
    elif job_status == "error":
        # Preserve the original failure and its timestamp when repairing an older catalog.
        return ExportTransition("error", prior_error if prior_error is not None else failure, False)
    return None

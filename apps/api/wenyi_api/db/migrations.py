"""Versioned PostgreSQL schema migrations.

The schema evolves through ordered Migration records persisted in the
schema_migrations table. Fresh databases start at the baseline migration;
databases created before versioning existed (a bare schema.sql run) are
detected by the missing version rows and upgraded to the idempotent baseline
without touching existing data. Startup refuses a database whose recorded
schema is newer than the migrations shipped with the application.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass
from typing import Any

_BASELINE_SQL = (pathlib.Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")

_VERSION_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

_SELECT_VERSIONS_SQL = "SELECT version FROM schema_migrations"
_RECORD_VERSION_SQL = "INSERT INTO schema_migrations(version) VALUES (%s)"


@dataclass(frozen=True)
class Migration:
    """One ordered schema step with a positive, strictly increasing version id."""

    version: int
    sql: str


MIGRATIONS: tuple[Migration, ...] = (
    Migration(version=1, sql=_BASELINE_SQL),
    # The per-chapter manual review flag has no reader or writer left; review
    # findings are dated by the chapter meta instead.
    Migration(version=2, sql="ALTER TABLE chapters DROP COLUMN IF EXISTS review_status"),
    Migration(
        version=3,
        sql="""
        CREATE INDEX IF NOT EXISTS idx_events_glossary_chapter
            ON events (project_id, (payload->'chapter')) WHERE type='batch_glossary_extracted';
        CREATE INDEX IF NOT EXISTS idx_jobs_active_kind
            ON jobs (project_id, kind, id DESC) WHERE status IN ('queued','running');
        CREATE INDEX IF NOT EXISTS idx_jobs_workflow
            ON jobs (project_id, id DESC) WHERE kind <> 'export';
        CREATE INDEX IF NOT EXISTS idx_jobs_export_owner
            ON jobs (project_id, (params->'export_id')) WHERE kind='export';
        """,
    ),
)

LATEST_VERSION = MIGRATIONS[-1].version


class SchemaVersionError(RuntimeError):
    """The database schema is newer than the migrations shipped with this build."""


def validate_migration_order(migrations: tuple[Migration, ...] = MIGRATIONS) -> None:
    """Fail fast when versions are duplicated, unordered or not positive."""
    versions = [migration.version for migration in migrations]
    if not versions or versions[0] < 1 or versions != sorted(set(versions)):
        raise SchemaVersionError("migration versions must be positive and strictly increasing")


def applied_versions(conn: Any) -> set[int]:
    """Read recorded versions, creating the version table when absent."""
    conn.execute(_VERSION_TABLE_SQL)
    rows = conn.execute(_SELECT_VERSIONS_SQL).fetchall()
    return {int(row[0]) for row in rows}


def run_migrations(conn: Any, migrations: tuple[Migration, ...] = MIGRATIONS) -> list[int]:
    """Apply pending migrations in order and return the recorded versions.

    Statements run inside the caller's transaction so an interrupted upgrade
    rolls back completely and the next startup retries from the same state.
    A database recorded ahead of LATEST_VERSION is rejected instead of guessed
    at, and legacy databases (tables without version rows) receive the
    idempotent baseline, which only adds missing objects.
    """
    validate_migration_order(migrations)
    known = applied_versions(conn)
    if known and max(known) > LATEST_VERSION:
        raise SchemaVersionError(
            f"database schema v{max(known)} is newer than application schema "
            f"v{LATEST_VERSION}; upgrade the application before connecting"
        )
    pending = [migration for migration in migrations if migration.version not in known]
    for migration in pending:
        conn.execute(migration.sql)
        conn.execute(_RECORD_VERSION_SQL, (migration.version,))
    return sorted(known | {migration.version for migration in pending})

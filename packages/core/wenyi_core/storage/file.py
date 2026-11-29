"""Local filesystem implementation of Storage for CLI workflows.

Compose :class:`wenyi_core.storage.run_store.RunStore` for JSON run state with
:class:`wenyi_core.glossary.store.GlossaryStore` for the SQLite glossary.
Domain services use the same storage interface as the Web backend.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from ..glossary.store import GlossaryStore, GlossaryTerm
from ..models.document import Chapter, Document
from .io_path import to_io_path
from .jsonl import iter_jsonl_records
from .protocol import STATUS_PENDING  # noqa: F401
from .run_store import STATUS_DONE, RunStore  # noqa: F401 (re-export)

# On-disk ownership marker. The file adapter can reject foreign workflow state
# without interpreting the owner's prompt/model settings or importing its code.
FILE_WORKFLOW_PROFILE = "sdk/prompt-profile.json"


def _require_unclaimed(run_dir: str) -> None:
    if os.path.lexists(to_io_path(os.path.join(run_dir, FILE_WORKFLOW_PROFILE))):
        raise ValueError("This book directory belongs to an isolated workflow")


class FileStorage:
    """Expose run state and glossary operations through a single file backend."""

    def __init__(
        self, run_dir: str, *, create: bool = True, require_default_workflow: bool = False
    ):
        if require_default_workflow:
            # Check before creating directories or recovering metadata.
            _require_unclaimed(run_dir)
        self._run = RunStore(run_dir, create=create)
        self._glossary: Optional[GlossaryStore] = None

    def require_default_workflow(self) -> None:
        _require_unclaimed(self.run_dir)

    def read_artifact(self, key: str) -> Any | None:
        return self._run.read_artifact(key)

    def write_artifact(self, key: str, value: Any) -> None:
        self._run.write_artifact(key, value)

    def delete_artifact(self, key: str) -> None:
        self._run.delete_artifact(key)

    def list_artifacts(self, prefix: str = "") -> list[str]:
        return self._run.list_artifacts(prefix)

    def append_artifact_record(self, key: str, record: dict) -> None:
        self._run.append_artifact_record(key, record)

    def read_artifact_records(self, key: str) -> list[dict]:
        return self._run.read_artifact_records(key)

    @property
    def _batch_glossary_event_cache(self):
        return self._run._batch_glossary_event_cache

    @_batch_glossary_event_cache.setter
    def _batch_glossary_event_cache(self, value):
        self._run._batch_glossary_event_cache = value

    def state_lock(self):
        return self._run.state_lock()

    def assemble_lock(self):
        return self._run.assemble_lock()

    def finish_initialization(self) -> None:
        self._run.finish_initialization()

    def ensure_source_identity(self, input_path: str, *, actual_sha256: str | None = None) -> str:
        return self._run.ensure_source_identity(
            input_path, actual_sha256=actual_sha256, recover_if_run_locked=True
        )

    def create_export_snapshot(self, *, actual_sha256: str):
        return self._run.create_export_snapshot(actual_sha256=actual_sha256)

    def save_chapter_with_status(self, chapter: Chapter, status: str) -> None:
        self._run.save_chapter_with_status(chapter, status)

    def save_annotation_contexts(self, data: dict) -> None:
        self._run.save_annotation_contexts(data)

    def load_annotation_contexts(self) -> dict | None:
        return self._run.load_annotation_contexts()

    def prepare_usage_commit(self, ledgers: dict[str, dict]) -> None:
        self._run.prepare_usage_commit(ledgers)

    def recover_usage(self) -> None:
        self._run.recover_usage()

    def record_timing(self, record: dict[str, Any]) -> dict[str, Any]:
        return self._run.record_timing(record)

    # Open the glossary lazily and reuse the connection within its lifetime.
    @property
    def _g(self) -> GlossaryStore:
        if self._glossary is None:
            self._glossary = GlossaryStore(self._run.glossary_path)
        return self._glossary

    # Paths used by assembly and CLI commands.
    @property
    def run_dir(self) -> str:
        return self._run.run_dir

    @property
    def source_dir(self) -> str:
        return self._run.source_dir

    @property
    def reviews_dir(self) -> str:
        return self._run.reviews_dir

    def chapter_path(self, ci: int) -> str:
        return self._run.chapter_path(ci)

    @property
    def glossary_path(self) -> str:
        return self._run.glossary_path

    @property
    def manifest_path(self) -> str:
        return self._run.manifest_path

    @property
    def event_log_path(self) -> str:
        return self._run.event_log_path

    @property
    def usage_path(self) -> str:
        return self._run.usage_path

    @property
    def initialization_path(self) -> str:
        return self._run.initialization_path

    # Storage lifecycle.
    def begin_initialization(self, source_hash: str) -> None:
        self.close()
        self._run.begin_initialization(source_hash)

    def exists(self) -> bool:
        return self._run.exists()

    def stage_document(self, doc: Document, *, source_hash: str | None = None) -> dict:
        """Write chapter files and return the manifest without committing it."""
        return self._run.stage_document(doc, source_hash=source_hash)

    def init_from_document(self, doc: Document) -> dict:
        """Stage a document, commit the manifest last and drop the initialization marker."""
        manifest = self._run.stage_document(doc)
        manifest["initialized"] = True
        self._run.save_manifest(manifest)
        self._run.finish_initialization()
        return manifest

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Hold the book lock and release owned glossary connections before unlocking."""
        with self._run.lock():
            try:
                yield
            finally:
                self.close()

    def close(self) -> None:
        if self._glossary is not None:
            self._glossary.close()
            self._glossary = None

    # Batch glossary checkpoints for resumable runs.
    @staticmethod
    def batch_glossary_key(start_index: int, count: int) -> str:
        return RunStore.batch_glossary_key(start_index, count)

    def completed_batch_glossary_keys(self, chapter: int) -> set[str]:
        return self._run.completed_batch_glossary_keys(chapter)

    # ── manifest ─────────────────────────────────────────────────────────
    def save_manifest(self, manifest: dict) -> None:
        self._run.save_manifest(manifest)

    def load_manifest(self) -> dict:
        return self._run.load_manifest()

    def set_chapter_status(self, ci: int, status: str) -> None:
        self._run.set_chapter_status(ci, status)

    def pending_chapters(self) -> list[int]:
        return self._run.pending_chapters()

    # Chapters and segments.
    def save_chapter(self, chapter: Chapter) -> None:
        self._run.save_chapter(chapter)

    def load_chapter(self, ci: int) -> Chapter:
        return self._run.load_chapter(ci)

    # Analysis, review results and usage.
    def save_analysis(self, data: dict) -> None:
        self._run.save_analysis(data)

    def load_analysis(self) -> Optional[dict]:
        return self._run.load_analysis()

    def load_latest_review_result(self) -> Optional[dict]:
        return self._run.load_latest_review_result()

    def save_usage(self, data: dict) -> None:
        self._run.save_usage(data)

    def load_usage(self) -> Optional[dict]:
        return self._run.load_usage()

    # Event logs.
    def log_event(self, event: str, **data: Any) -> None:
        self._run.log_event(event, **data)

    def list_events(self, *, event_type: Optional[str] = None, limit: int = 200) -> list[dict]:
        rows = [
            row
            for row in iter_jsonl_records(self._run.event_log_path)
            if not event_type or row.get("event") == event_type
        ]
        return rows[-limit:] if limit else rows

    # Glossary operations delegated to GlossaryStore.
    def get_term(self, source: str) -> Optional[GlossaryTerm]:
        return self._g.get_term(source)

    def get_terms(self, sources: list[str]) -> list[GlossaryTerm]:
        return self._g.get_terms(sources)

    def list_terms_page(
        self, *, q: str = "", term_type: str = "", offset: int = 0, limit: int = 100
    ) -> tuple[list[GlossaryTerm], int]:
        return self._g.list_terms_page(q=q, term_type=term_type, offset=offset, limit=limit)

    def upsert_term(self, term: GlossaryTerm, chapter: Optional[int] = None) -> str:
        return self._g.upsert_term(term, chapter=chapter)

    def all_terms(self) -> list[GlossaryTerm]:
        if self._glossary is not None:
            return self._glossary.all_terms()
        if not os.path.isfile(self.glossary_path):
            return []
        return GlossaryStore.load_terms_readonly(self.glossary_path)

    def terms_in(self, terms: list[GlossaryTerm], text: str) -> list[GlossaryTerm]:
        return GlossaryStore.terms_in(terms, text)

    def resolve_term(self, source: str, target: str) -> bool:
        return self._g.resolve_term(source, target)

    def delete_term(self, source: str) -> bool:
        cursor = self._g.conn.execute("DELETE FROM glossary WHERE source=?", (source,))
        self._g.conn.commit()
        return cursor.rowcount > 0

    def mark_conflicts_resolved(self, source: str) -> None:
        self._g.mark_conflicts_resolved(source)

    def open_conflicts(self) -> list[dict]:
        return self._g.open_conflicts()

    def stats(self) -> dict[str, int]:
        return self._g.stats()

"""An explicitly scoped local or host-provided workspace for the official book workflow."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Config
from ..events import ProgressFn
from ..export_paths import NumberedOutput
from ..i18n.languages import validate_run_languages
from ..ingest.source_hash import source_sha256
from ..llm.base import LLMClient
from ..llm.factory import build_client
from ..models.glossary import GlossaryTerm
from ..pipeline.orchestrator import BookStages, ReviewSession
from ..pipeline.prepare.input_preparation import locate_input_run
from ..review.models import ReviewOutcome
from ..storage.file import FileStorage
from ..storage.protocol import STATUS_DONE, Storage
from ._book_profile import PROFILE_ROOT, BookRuntime, claim_profile, require_profile
from .prompts import _check_book_routing, workflow_prompt_namespace
from .terms import GlossaryInput, term_snapshot

__all__ = ["BookStatus", "BookWorkflow", "open_workflow"]


@dataclass(frozen=True)
class BookStatus:
    source_sha256: str
    chapters: tuple[int, ...]
    pending: tuple[int, ...]
    usage: dict[str, Any]


class _BookRunner(BookStages):
    """SDK-only routing for inspect, approve and recover as distinct operations."""

    @contextmanager
    def _new_review_operation(
        self, input_path: str, progress: ProgressFn | None
    ) -> Iterator[ReviewSession]:
        with self._review_scope(input_path, progress) as session:
            if session.autofix.has_pending_publication(session.store):
                raise ValueError(
                    "Resume the interrupted Autofix publication before starting a review"
                )
            yield session

    def inspect_review(self, input_path: str, *, progress: ProgressFn | None) -> ReviewOutcome:
        with self._new_review_operation(input_path, progress) as session:
            store, review = session.store, session.review
            return review.run_session(store, review.session_terms(store), progress=progress)

    def publish_review(
        self, input_path: str, review_id: str, *, progress: ProgressFn | None
    ) -> ReviewOutcome:
        if not self.config.pipeline.review_autofix:
            raise ValueError("Enable pipeline.review_autofix to publish a completed review")
        with self._new_review_operation(input_path, progress) as session:
            store, review = session.store, session.review
            terms = review.session_terms(store)
            outcome = review.reviewed_for_publication(store, terms, review_id)
            return session.autofix.run(store, outcome, terms, progress=progress)

    def resume_publication(
        self, input_path: str, *, progress: ProgressFn | None
    ) -> ReviewOutcome | None:
        with self._review_scope(input_path, progress) as session:
            return session.autofix.resume_pending(session.store, progress=progress)


class BookWorkflow:
    """Use inside open_workflow(). No background queue or implicit publishing."""

    def __init__(
        self, source: str, runner: _BookRunner, store: Storage, *, namespace: str | None = None
    ):
        self._source = source
        self._runner = runner
        self._store = store
        self._namespace = namespace
        self._closed = False

    @property
    def _live(self) -> _BookRunner:
        if self._closed:
            raise RuntimeError("This book workflow has been closed")
        require_profile(self._store, self._namespace)
        return self._runner

    def prepare(self, *, progress: ProgressFn | None = None) -> None:
        """Prepare and checkpoint the book, without starting body translation."""
        self._live.prepare_for_translation(self._source, progress=progress)

    def translate(self, *, chapter: int | None = None, progress: ProgressFn | None = None) -> None:
        """Prepare as needed, then translate pending work; no whole-book Review or export."""
        self._live.run(self._source, only_chapter=chapter, progress=progress)

    def review(self, *, progress: ProgressFn | None = None) -> ReviewOutcome:
        """Inspect every finished chapter in shadow, never publish or recover formal writes."""
        return self._live.inspect_review(self._source, progress=progress)

    def publish_review(
        self, review_id: str, *, progress: ProgressFn | None = None
    ) -> ReviewOutcome:
        """Publish only this still-current report using the configured Autofix service."""
        return self._live.publish_review(self._source, review_id, progress=progress)

    def resume_publication(self, *, progress: ProgressFn | None = None) -> ReviewOutcome | None:
        """Finish an interrupted, already-authorized index. No index means no new work."""
        return self._live.resume_publication(self._source, progress=progress)

    def export(
        self,
        destination: str | Path,
        *,
        format: str,
        overwrite: bool = False,
        progress: ProgressFn | None = None,
    ) -> tuple[Path, ...]:
        """Render a consistent snapshot; an existing destination is numbered by default."""
        output = str(destination)
        result = self._live.run_assemble(
            self._source,
            out_format=format,
            out_path=output if overwrite else NumberedOutput(output, lambda *_: None),
            progress=progress,
        )
        return tuple(Path(path) for path in result["outputs"])

    @contextmanager
    def _initialized(self) -> Iterator[Storage]:
        config = self._live.config
        with self._store.lock():
            if not self._store.exists():
                raise ValueError("Prepare the book before inspecting or editing its saved state")
            manifest = self._store.load_manifest()
            validate_run_languages(manifest, config.source_lang, config.target_lang)
            self._store.ensure_source_identity(
                self._source, actual_sha256=source_sha256(self._source)
            )
            yield self._store

    def status(self) -> BookStatus:
        with self._initialized() as store, store.state_lock():
            manifest = store.load_manifest()
            chapters = manifest["chapters"]
            return BookStatus(
                manifest["source_sha256"],
                tuple(row["index"] for row in chapters),
                tuple(row["index"] for row in chapters if row["status"] != STATUS_DONE),
                store.load_usage() or {},
            )

    def glossary(self) -> tuple[GlossaryTerm, ...]:
        with self._initialized() as store:
            return tuple(store.all_terms())

    def add_terms(self, terms: GlossaryInput) -> None:
        """Admit terms through the storage adapter's normal conflict rules."""
        snapshot = term_snapshot(terms)
        with self._initialized() as store:
            for term in snapshot:
                store.upsert_term(term)

    def resolve_term(self, source: str, target: str) -> bool:
        """Choose a mapping for an existing term. Does not rewrite past translations."""
        with self._initialized() as store:
            if not store.resolve_term(source, target):
                return False
            store.mark_conflicts_resolved(source)
            return True


@contextmanager
def open_workflow(
    source: str | Path,
    config: Config,
    *,
    client: LLMClient | None = None,
    storage: Storage | None = None,
    allow_glossary_notes: bool = False,
    mineru_token_resolver: Callable[[], str | None] | None = None,
) -> Iterator[BookWorkflow]:
    """Open one book for synchronous, resumable stages. An injected store stays caller-owned.

    Use a dedicated client during the context so accounting belongs to this book.
    Revisioned SDK prompts get an isolated local state root; unmanaged stores
    cannot assert that their pre-existing caches use these prompts.
    """
    path = str(Path(source).resolve(strict=True))
    bound = config.model_copy(deep=True)
    model = client if client is not None else build_client(bound)
    _check_book_routing(model, bound)
    namespace = workflow_prompt_namespace(model)
    if namespace is not None:
        if storage is not None:
            raise ValueError("A versioned prompt workflow requires SDK-managed local storage")
        bound.state_dir = str(Path(bound.state_dir) / PROFILE_ROOT / namespace)
    with ExitStack() as stack:
        if storage is None:
            run_dir, _ = locate_input_run(path, bound)
            owned = FileStorage(run_dir, create=False)
            stack.callback(owned.close)
            if namespace is not None:
                claim_profile(owned, namespace)
            storage = owned
        if namespace is None:
            require_profile(storage, namespace)
        stack.enter_context(model.preserve_event_sink())
        runtime = BookRuntime(
            bound,
            model,
            storage,
            namespace=namespace,
            allow_glossary_notes=allow_glossary_notes,
        )
        runner = _BookRunner(runtime, mineru_token_resolver=mineru_token_resolver)
        workflow = BookWorkflow(path, runner, storage, namespace=namespace)
        try:
            yield workflow
        finally:
            workflow._closed = True

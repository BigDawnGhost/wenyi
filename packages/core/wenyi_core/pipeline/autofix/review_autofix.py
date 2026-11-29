"""Review Autofix publication service.
The review engine stays read-only. After its results are persisted, overlay changes on an
immutable working snapshot and verify remaining issues by paragraph through the bounded
evidence loop. Prepare every candidate and persist autofix/index.json before modifying
formal chapter target text, enabling idempotent recovery through before/after hashes.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from ...events import ProgressFn
from ...llm.usage import validate_usage
from ...models.glossary import GlossaryTerm
from ...review.models import ReviewOutcome
from ...review.run_store import ReviewRunStore
from ...storage.protocol import Storage
from ..annotate.docx_styles import DocxStyleService
from .autofix_candidates import AutofixCandidateService
from .autofix_plan import prepare_identity, save_plan
from .autofix_publish import AutofixPublisher

if TYPE_CHECKING:
    from ..annotate.annotations import AnnotationService
    from ..run.runtime import PipelineRuntime


class ReviewAutofixService:
    """Publish read-only review recommendations to formal chapters with a recoverable index."""

    def __init__(self, runtime: PipelineRuntime, annotations: AnnotationService):
        self._runtime = runtime
        self._publisher = AutofixPublisher(annotations, DocxStyleService(runtime))
        self._candidates = AutofixCandidateService(
            runtime.config, runtime.client, runtime.analyzer.style_brief
        )

    @staticmethod
    def _review_result(debug: ReviewRunStore) -> dict[str, Any] | None:
        result = debug.load_json("result.json")
        return result if isinstance(result, dict) else None

    @staticmethod
    def _index(debug: ReviewRunStore) -> dict[str, Any] | None:
        result = debug.load_json("autofix/index.json")
        return result if isinstance(result, dict) else None

    def _pending_publication(
        self, store: Storage
    ) -> tuple[ReviewRunStore, dict[str, Any], dict[str, Any]] | None:
        """Inspect the same index for admission and recovery, without writing anything."""
        for name in ReviewRunStore.list_review_ids(store):
            if not name.startswith("review-"):
                continue
            run_dir = os.path.join(store.reviews_dir, name)
            debug = ReviewRunStore.open_existing(run_dir, storage=store)
            result = self._review_result(debug)
            if result is None:
                continue
            index = self._index(debug)
            # Handle only the newest valid review. If it lacks an index, the normal path reuses its result
            # and plans autofix; never bypass it to publish an older leftover index.
            if index is None:
                return None
            status = index.get("status")
            result_autofix = result.get("autofix")
            if status == "applying" or (
                status in {"completed", "partial"} and not isinstance(result_autofix, dict)
            ):
                return debug, index, result
            # Newest directories come first; once the newest is complete, never publish earlier indices.
            if status in {"completed", "partial"}:
                return None
        return None

    def has_pending_publication(self, store: Storage) -> bool:
        """Whether an already-authorized publication needs recovery; does not apply it."""
        return self._pending_publication(store) is not None

    def resume_pending(
        self,
        store: Storage,
        *,
        progress: ProgressFn | None = None,
    ) -> ReviewOutcome | None:
        """Finish interrupted indexed publication before repeating review or agent calls."""
        pending = self._pending_publication(store)
        if pending is None:
            return None
        debug, index, result = pending
        if index.get("status") == "applying":
            debug.log_event("review_autofix_resumed", review_id=debug.review_id)
            return self._apply_index(store, debug, index, result, progress=progress)
        return self._publisher.finish(store, debug, index, result)

    def run(
        self,
        store: Storage,
        outcome: ReviewOutcome,
        all_terms: list[GlossaryTerm],
        *,
        progress: ProgressFn | None = None,
    ) -> ReviewOutcome:
        """Flush completed model responses even if planning or publication is interrupted."""
        if not self._runtime.config.pipeline.review_autofix:
            return outcome
        debug = ReviewRunStore.open_existing(outcome.run_dir, storage=store)
        try:
            return self._run(store, outcome, all_terms, progress=progress)
        finally:
            self._save_usage_delta(store, debug, scope="review_autofix")

    def _run(
        self,
        store: Storage,
        outcome: ReviewOutcome,
        all_terms: list[GlossaryTerm],
        *,
        progress: ProgressFn | None = None,
    ) -> ReviewOutcome:
        """Prepare final candidates and an index for a completed review, then publish
        idempotently.
        """
        if not self._runtime.config.pipeline.review_autofix:
            return outcome
        debug = ReviewRunStore.open_existing(outcome.run_dir, storage=store)
        validate_usage(debug.load_usage())
        existing = self._index(debug)
        if existing is not None:
            status = existing.get("status")
            if status == "applying":
                return self._apply_index(
                    store,
                    debug,
                    existing,
                    outcome.result,
                    progress=progress,
                )
            if status in {"completed", "partial"}:
                return self._publisher.finish(store, debug, existing, outcome.result)

        inference = prepare_identity(debug, self._runtime.llm_config)
        manifest = store.load_manifest()
        chapters = [
            store.load_chapter(row["index"])
            for row in manifest.get("chapters", [])
            if isinstance(row.get("index"), int)
        ]
        candidates = self._candidates.prepare(
            chapters,
            store.load_analysis() or {},
            outcome,
            all_terms,
            debug,
            progress=progress,
            annotation_context_registry=store.load_annotation_contexts(),
        )
        index = dict(save_plan(chapters, candidates, inference, debug, outcome))
        self._save_usage_delta(store, debug, scope="review_autofix_agent")
        return self._apply_index(
            store,
            debug,
            index,
            outcome.result,
            progress=progress,
        )

    def _save_usage_delta(
        self,
        store: Storage,
        debug: ReviewRunStore,
        *,
        scope: str,
    ) -> None:
        """Merge unflushed runtime calls into both the review ledger and whole-book totals."""
        self._runtime.usage.flush(store, scope=scope, review=debug)

    def _apply_index(
        self,
        store: Storage,
        debug: ReviewRunStore,
        index: dict[str, Any],
        result: dict[str, Any],
        *,
        progress: ProgressFn | None,
    ) -> ReviewOutcome:
        self._publisher.apply(store, debug, index, progress=progress)
        self._save_usage_delta(store, debug, scope="review_autofix_publish")
        return self._publisher.finish(store, debug, index, result)

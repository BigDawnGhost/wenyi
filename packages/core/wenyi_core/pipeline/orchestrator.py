"""The public orchestration facade for workflow control.
Assemble runtime and preparation, translation, annotation, review, autofix and finalization
services. Route steps, order stages, choose lock scopes, forward
progress and propagate exceptions with consistent return structures.
All parsing, model calls, state I/O, pools, glossary operations, alignment, review state
machines, exports and accounting belong to domain services. This facade must not
directly depend on agents, ingest, glossary, assemble or ThreadPoolExecutor, nor read/write
state files.
Dependencies flow from CLI to Orchestrator, then Runtime/domain services, then
agents/ingest/glossary/assemble/RunStore. Lower layers must never import this module.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from wenyi_core.config import Config
from wenyi_core.events import ProgressFn
from wenyi_core.files.export_paths import NumberedOutput
from wenyi_core.storage import Storage

from .annotate.annotations import AnnotationService
from .autofix.review_autofix import ReviewAutofixService
from .customization import BookCustomization
from .finalize.finalization import AssemblyService
from .prepare.preparation import PreparationService
from .review.review_workflow import ReviewService
from .run.runtime import LLMClient, PipelineRuntime
from .translate.translation import TranslationService


class Orchestrator:
    """Assemble runtime/services and control only step routing and lock scopes."""

    # Optional stages and the complete workflow.
    ALL_STEPS = ("translate", "review", "assemble")

    def __init__(
        self,
        config: Config,
        client: LLMClient | None = None,
        storage: Storage | None = None,
        *,
        allow_glossary_notes: bool = False,
        mineru_token_resolver: Callable[[], str | None] | None = None,
        workflow_run_id: str | None = None,
        customization: BookCustomization | None = None,
    ):
        """Assemble shared runtime and domain services without domain I/O."""
        self.config = config
        self._runtime = PipelineRuntime(
            config,
            client=client,
            storage=storage,
            allow_glossary_notes=allow_glossary_notes,
            customization=customization,
        )
        self.client = self._runtime.client
        self._preparation = PreparationService(
            self._runtime, mineru_token_resolver=mineru_token_resolver
        )
        self._annotations = AnnotationService(self._runtime)
        self._translation = TranslationService(self._runtime, self._annotations)
        self._review = ReviewService(self._runtime, workflow_run_id=workflow_run_id)
        self._review_autofix = ReviewAutofixService(self._runtime, self._annotations)
        self._assembly = AssemblyService(self._runtime)

    # Public entry points.
    def prepare(self, input_path: str, *, progress: ProgressFn | None = None) -> Storage:
        """Parse input and locate state; initialize first runs under the book lock."""
        with self._runtime.track_workflow("prepare"):
            return self._preparation.prepare(input_path, progress=progress)

    def prepare_for_translation(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
    ) -> Storage:
        """Complete all preparation without translating body text.
        Parse the document, detect language, optionally prescan chapters, analyze style and
        character voices, and optionally synthesize a synopsis. Initialized runs reuse persisted
        results; incomplete initialization is rebuilt on retry.
        """
        with self._runtime.track_workflow("prepare"):
            store = self._preparation.prepare(input_path, progress=progress)
            with store.lock():
                try:
                    self._preparation.activate(store, phase="translation")
                    self._preparation.ensure_understanding(store, progress=progress)
                    self._runtime.log_event(
                        store,
                        "translation_prepared",
                        input_path=input_path,
                        book_understanding=self.config.pipeline.book_understanding,
                    )
                finally:
                    self._runtime.usage.flush(store, scope="prepare")
            return store

    def run(
        self,
        input_path: str,
        *,
        only_chapter: int | None = None,
        progress: ProgressFn | None = None,
    ) -> Storage:
        """Prepare state and translate pending chapters under the book lock."""
        with self._runtime.track_workflow("translate"):
            store = self._preparation.prepare(input_path, progress=progress)
            with store.lock():
                return self._run_locked(
                    store,
                    only_chapter=only_chapter,
                    progress=progress,
                )

    def _run_locked(
        self,
        store: Storage,
        *,
        only_chapter: int | None,
        progress: ProgressFn | None,
    ) -> Storage:
        """Restore languages, validate chapter selection, build the synopsis and delegate
        translation.
        """
        try:
            manifest = store.load_manifest()
            chapter_indices = {chapter.get("index") for chapter in manifest.get("chapters", [])}
            if only_chapter is not None and only_chapter not in chapter_indices:
                available = sorted(index for index in chapter_indices if isinstance(index, int))
                valid_range = f"0–{available[-1]}" if available else "no translatable chapters"
                raise ValueError(
                    f"Chapter index {only_chapter} does not exist; available range: {valid_range}"
                )
            self._preparation.activate(store, phase="translation")
            book_synopsis = self._preparation.ensure_understanding(store, progress=progress)
            return self._translation.run(
                store,
                book_synopsis=book_synopsis,
                only_chapter=only_chapter,
                progress=progress,
            )
        finally:
            # Prescan can stop before translation's own usage checkpoint is reached.
            self._runtime.usage.flush(store, scope="translate")

    def run_review(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """Run complete review and publish autofix results when configured."""
        with self._runtime.track_workflow("review"):
            store = self._preparation.locate_existing(input_path, progress=progress)
            with store.lock():
                self._preparation.activate(store)
                terms = self._review.session_terms(store)
                outcome = self._run_review_locked(
                    store,
                    terms,
                    progress=progress,
                )
            return {
                "store": store,
                "review_issues": outcome.issues,
                "review_changes": outcome.changes,
                "review_result": outcome.result,
                "review_dir": outcome.run_dir,
            }

    def _run_review_locked(
        self,
        store: Storage,
        terms: Any,
        *,
        progress: ProgressFn | None,
    ) -> Any:
        """Run read-only review under the book lock, then enter the separate optional autofix
        publisher.
        """
        resumed = self._review_autofix.resume_pending(store, progress=progress)
        if resumed is not None:
            return resumed
        outcome = self._review.run_session(store, terms, progress=progress)
        if not self.config.pipeline.review_autofix:
            return outcome
        return self._review_autofix.run(store, outcome, terms, progress=progress)

    def run_assemble(
        self,
        input_path: str,
        *,
        out_format: str | None = None,
        out_path: str | NumberedOutput | None = None,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """Export an existing-state snapshot without waiting for ongoing whole-book
        translation.
        """
        with self._runtime.track_workflow("assemble"):
            store = self._preparation.locate_existing(input_path, progress=progress)
            self._runtime.log_event(
                store,
                "run_steps_started",
                steps=["assemble"],
                input_path=input_path,
            )
            outputs = self._assembly.assemble_snapshot(
                store,
                input_path=input_path,
                progress=progress,
                out_format=out_format,
                out_path=out_path,
            )
            self._runtime.log_event(
                store, "run_steps_finished", steps=["assemble"], outputs=outputs
            )
            return {
                "store": store,
                "output": outputs[0] if outputs else None,
                "outputs": outputs,
                "review_issues": [],
                "review_changes": [],
                "review_result": None,
                "review_dir": None,
            }

    def run_steps(
        self,
        input_path: str,
        steps,
        *,
        progress: ProgressFn | None = None,
        out_format: str | None = None,
        out_path: str | NumberedOutput | None = None,
    ) -> dict[str, Any]:
        """Run any requested subset of ALL_STEPS."""
        steps = set(steps)
        unknown = steps - set(self.ALL_STEPS)
        if unknown:
            raise ValueError("Unknown workflow steps: " + ", ".join(sorted(unknown)))
        with self._runtime.track_workflow("workflow"):
            run_steps_input = sorted(steps)
            if steps == {"review"}:
                reviewed = self.run_review(input_path, progress=progress)
                return {
                    "store": reviewed["store"],
                    "output": None,
                    "outputs": [],
                    "review_issues": reviewed["review_issues"],
                    "review_changes": reviewed["review_changes"],
                    "review_result": reviewed["review_result"],
                    "review_dir": reviewed["review_dir"],
                }
            if steps == {"assemble"}:
                return self.run_assemble(
                    input_path,
                    out_format=out_format,
                    out_path=out_path,
                    progress=progress,
                )

            if "translate" in steps:
                store = self.run(input_path, progress=progress)
            else:
                store = self._preparation.prepare(input_path, progress=progress)
                self._preparation.activate(store)
            with store.lock():
                return self._finish_steps_locked(
                    store,
                    input_path=input_path,
                    steps=steps,
                    run_steps_input=run_steps_input,
                    progress=progress,
                    out_format=out_format,
                    out_path=out_path,
                )

    def _finish_steps_locked(
        self,
        store: Storage,
        *,
        input_path: str,
        steps: set[str],
        run_steps_input: list[str],
        progress: ProgressFn | None,
        out_format: str | None,
        out_path: str | NumberedOutput | None,
    ) -> dict[str, Any]:
        """Delegate review and assembly under the book lock and return combined results."""
        self._runtime.log_event(
            store,
            "run_steps_started",
            steps=run_steps_input,
            input_path=input_path,
        )

        review_issues: list[dict] = []
        review_changes: list[dict] = []
        review_result: dict[str, Any] | None = None
        review_dir: str | None = None
        try:
            if "review" in steps:
                # Flush earlier stage deltas first so session usage.json contains only review calls.
                self._runtime.usage.flush(store, scope="pipeline")
                terms = self._review.session_terms(store)
                outcome = self._run_review_locked(
                    store,
                    terms,
                    progress=progress,
                )
                review_issues = outcome.issues
                review_changes = outcome.changes
                review_result = outcome.result
                review_dir = outcome.run_dir
                self._annotations.repair_fallbacks(store, progress=progress, objects_only=True)
        finally:
            self._runtime.usage.flush(store, scope="pipeline")

        outputs: list[str] = []
        if "assemble" in steps:
            outputs = self._assembly.assemble_live(
                store,
                input_path=input_path,
                progress=progress,
                out_format=out_format,
                out_path=out_path,
            )

        self._runtime.log_event(
            store,
            "run_steps_finished",
            steps=run_steps_input,
            outputs=outputs,
        )
        return {
            "store": store,
            "output": outputs[0] if outputs else None,
            "outputs": outputs,
            "review_issues": review_issues,
            "review_changes": review_changes,
            "review_result": review_result,
            "review_dir": review_dir,
        }

    def run_all(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
        out_format: str | None = None,
        out_path: str | NumberedOutput | None = None,
    ) -> dict[str, Any]:
        """Translate, optionally review and assemble, returning combined results."""
        steps = {"translate", "assemble"}
        if self.config.pipeline.review:
            steps.add("review")
        return self.run_steps(
            input_path,
            steps,
            progress=progress,
            out_format=out_format,
            out_path=out_path,
        )

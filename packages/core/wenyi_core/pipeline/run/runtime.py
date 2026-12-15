"""Shared runtime owning Config, LLMClient and every model step for one Orchestrator.
This is neither a global singleton nor a guarantee of concurrent reuse across books.
Centralize construction to avoid duplicate clients/accounting or lost language state.
Restore manifest languages into config and all steps.
Compose one usage coordinator; own event sinks, language restoration and source hashes.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from wenyi_core import Aligner, Analyst, Polisher, Reviewer, TermExtractor, Translator
from wenyi_core.config import Config
from wenyi_core.files.source_hash import source_sha256
from wenyi_core.i18n.languages import (
    require_language,
    require_source_language,
    validate_run_languages,
)
from wenyi_core.llm.base import LLMClient
from wenyi_core.llm.factory import build_client
from wenyi_core.llm.routing import resolve_routes
from wenyi_core.llm.usage import validate_usage
from wenyi_core.storage import Storage
from wenyi_core.timing import RunTimer

from ..customization import BookCustomization
from .runtime_usage import UsageCoordinator


class PipelineRuntime:
    """Shared pipeline clients, model steps, accounting, languages and source identity."""

    def __init__(
        self,
        config: Config,
        client: LLMClient | None = None,
        storage: Storage | None = None,
        *,
        allow_glossary_notes: bool = False,
        customization: BookCustomization | None = None,
    ):
        """Initialize the shared LLM client, usage checkpoint and model steps."""
        self.storage = storage
        self.config = config
        self.customization = customization or BookCustomization()
        if customization is not None:
            customization.apply(config)
        self._allow_glossary_notes = allow_glossary_notes
        from wenyi_core.formats.assemble.policy import WRITER_OPERATIONS
        from wenyi_core.i18n.policy.registry import validate_implementations
        from wenyi_core.i18n.prompts import PROMPT_OPERATIONS
        from wenyi_core.llm.operations import OPERATIONS

        validate_implementations(
            {
                **WRITER_OPERATIONS,
                "prompt.compose": PROMPT_OPERATIONS,
            },
            tuple(OPERATIONS),
        )
        self.llm_config = config.llm.model_copy(deep=True)
        self.client = client or build_client(config)
        self._timer: RunTimer | None = None
        self.usage = UsageCoordinator(self.client)
        # The same steps an outside workflow would use, sharing one configuration.
        step = self.customization.step
        self.analyst: Analyst = step(Analyst).from_config(self.client, config)
        self.translator: Translator = step(Translator).from_config(self.client, config)
        self.reviewer: Reviewer = step(Reviewer).from_config(self.client, config)
        self.polisher: Polisher = step(Polisher).from_config(self.client, config)
        self.extractor: TermExtractor = step(TermExtractor).from_config(self.client, config)
        self.aligner: Aligner = step(Aligner).from_config(self.client, config)

    def require_glossary_note_access(self) -> None:
        """Check generation permission, independently of consuming saved glossary notes."""
        if self.config.pipeline.glossary_note_workers and not self._allow_glossary_notes:
            raise ValueError("Incremental glossary notes require an opted-in workflow runner.")

    def get_store(self, run_dir: str, *, create: bool = True) -> Storage:
        """Bind injected Web storage or construct CLI file storage at the boundary."""
        if self.storage is not None:
            return self.storage
        from wenyi_core.storage.file import FileStorage

        return FileStorage(run_dir, create=create)

    @contextmanager
    def track_workflow(self, operation: str) -> Iterator[None]:
        """Count nested stage entry points once, as part of their outer workflow."""
        if self._timer is not None:
            yield
            return
        with RunTimer(operation) as timer:
            self._timer = timer
            try:
                yield
            finally:
                self._timer = None

    def bind_timing(self, store: Storage) -> None:
        """Attach timing after source validation or a successful manifest commit."""
        if self._timer is not None:
            self._timer.store = store

    # Events and usage.
    def log_event(self, store: Storage, event: str, **payload: Any) -> None:
        """Append a run-level event to the current book's event log."""
        store.log_event(event, **payload)

    def bind_llm_events(self, store: Storage) -> None:
        """Append provider retry events to the current book log as they occur."""
        validate_usage(store.load_usage())
        self.client.set_event_sink(store.log_event)
        store.log_event(
            "llm_routing_plan",
            routes={
                operation: route.describe()
                for operation, route in resolve_routes(self.llm_config).items()
            },
        )

    # Source identity.
    def ensure_store_source(self, store: Storage, input_path: str) -> str:
        """Validate that candidate state belongs to the current input."""
        validate_run_languages(
            store.load_manifest(), self.config.source_lang, self.config.target_lang
        )
        digest = store.ensure_source_identity(
            input_path,
            actual_sha256=source_sha256(input_path),
        )
        self.bind_timing(store)
        return digest

    # Language resolution.
    def apply_language(self, lang: str, *, source_identity: str = "") -> None:
        """Apply detected source language to config and all steps after auto detection."""
        resolved = lang or self.config.source_lang
        source = require_source_language(resolved)
        target = require_language(self.config.target_lang)
        if source and target and source == target:
            raise ValueError(
                f"Source and target languages are identical ({source}); no translation is needed. "
                "Change language.source or language.target in config.yaml."
            )
        self.config.source_lang = source
        self.config.target_lang = target
        self.config.freeze_language_policies(source_identity)
        for step in (
            self.analyst,
            self.translator,
            self.reviewer,
            self.polisher,
            self.extractor,
            self.aligner,
        ):
            step.refresh_languages()

    def apply_manifest_languages(self, manifest: dict[str, Any]) -> None:
        """Restore saved source/target languages and propagate them to all steps."""
        validate_run_languages(manifest, self.config.source_lang, self.config.target_lang)
        self.apply_language(
            manifest["source_lang"], source_identity=manifest.get("source_sha256", "")
        )

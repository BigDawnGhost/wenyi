"""Shared runtime owning Config, LLMClient and every agent for one Orchestrator.
This is neither a global singleton nor a guarantee of concurrent reuse across books.
Centralize construction to avoid duplicate clients/accounting or lost language state.
Restore manifest languages into config and all agents.
Compose one usage coordinator; own event sinks, language restoration and source hashes.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ...agents.analyzer import Analyzer
from ...agents.annotation_aligner import AnnotationAligner
from ...agents.glossary_extractor import GlossaryExtractor
from ...agents.polisher import Polisher
from ...agents.reviewer import Reviewer
from ...agents.synopsis import Synopsizer
from ...agents.title_translator import TitleTranslator
from ...agents.translator import Translator
from ...config import Config
from ...i18n.languages import require_language, validate_run_languages
from ...llm.base import LLMClient
from ...llm.factory import build_client
from ...llm.routing import resolve_routes
from ...llm.usage import validate_usage
from ...storage.protocol import Storage, WorkflowOwnedStore
from ...storage.run_store import source_sha256
from ...timing import RunTimer
from .runtime_usage import UsageCoordinator


class PipelineRuntime:
    """Shared pipeline clients, agents, accounting, languages and source identity."""

    def __init__(
        self,
        config: Config,
        client: LLMClient | None = None,
        storage: Storage | None = None,
        *,
        allow_glossary_notes: bool = False,
    ):
        """Initialize the shared LLM client, usage checkpoint and pipeline agents."""
        self.storage = storage
        self.config = config
        self._allow_glossary_notes = allow_glossary_notes
        from ...assemble.policy import WRITER_OPERATIONS
        from ...i18n.policy.registry import validate_implementations
        from ...i18n.prompts import PROMPT_OPERATIONS
        from ...llm.operations import OPERATIONS

        validate_implementations(
            {
                **WRITER_OPERATIONS,
                "prompt.compose": PROMPT_OPERATIONS,
            },
            tuple(OPERATIONS),
        )
        self.llm_config = config.llm.model_copy(deep=True)
        self.client = client if client is not None else build_client(config)
        if self.client.model_state_key is not None or self.client.prompt_operations:
            self._validate_isolated_store(storage)
        elif isinstance(storage, WorkflowOwnedStore):
            storage.require_default_workflow()
        self._timer: RunTimer | None = None
        self.usage = UsageCoordinator(self.client)
        self.analyzer = Analyzer(self.client, config)
        self.synopsizer = Synopsizer(self.client, config)
        self.translator = Translator(self.client, config)
        self.title_translator = TitleTranslator(self.client, config)
        self.reviewer = Reviewer(self.client, config)
        self.polisher = Polisher(self.client, config)
        self.extractor = GlossaryExtractor(self.client, config)
        self.annotation_aligner = AnnotationAligner(self.client, config)

    def _validate_isolated_store(self, store: Storage | None) -> None:
        """Only a host that can validate a dedicated store may run a custom client."""
        raise ValueError("Custom model or prompt revisions require isolated book state")

    def require_glossary_note_access(self) -> None:
        """Check generation permission, independently of consuming saved glossary notes."""
        if self.config.pipeline.glossary_note_workers and not self._allow_glossary_notes:
            raise ValueError("Incremental glossary notes require an opted-in workflow runner.")

    def get_store(self, run_dir: str, *, create: bool = True) -> Storage:
        """Bind injected Web storage or construct CLI file storage at the boundary."""
        if self.storage is not None:
            return self.storage
        from ...storage.file import FileStorage

        return FileStorage(run_dir, create=create, require_default_workflow=True)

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
        store.log_event("llm_routing_plan", **self._routing_plan())

    def _routing_plan(self) -> dict[str, Any]:
        """Describe the effective routing for the book event log."""
        return {
            "routes": {
                operation: route.describe()
                for operation, route in resolve_routes(self.llm_config).items()
            }
        }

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
        """Apply detected source language to config and all agents after auto detection."""
        resolved = lang or self.config.source_lang
        source = require_language(resolved)
        target = require_language(self.config.target_lang)
        if source and target and source == target:
            raise ValueError(
                f"Source and target languages are identical ({source}); no translation is needed. "
                "Change language.source or language.target in config.yaml."
            )
        self.config.source_lang = source
        self.config.target_lang = target
        self.config.freeze_language_policies(source_identity)
        for ag in (
            self.analyzer,
            self.synopsizer,
            self.translator,
            self.title_translator,
            self.reviewer,
            self.polisher,
            self.extractor,
            self.annotation_aligner,
        ):
            ag.src = source
            ag.tgt = self.config.target_lang
            ag.language_policy = self.config.language_policy(ag.policy_phase)

    def apply_manifest_languages(self, manifest: dict[str, Any]) -> None:
        """Restore saved source/target languages and propagate them to all agents."""
        validate_run_languages(manifest, self.config.source_lang, self.config.target_lang)
        self.apply_language(
            manifest["source_lang"], source_identity=manifest.get("source_sha256", "")
        )

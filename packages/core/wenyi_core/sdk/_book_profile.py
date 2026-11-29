"""Local state admission and diagnostics for custom book clients."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import Config
from ..llm.base import LLMClient
from ..pipeline.run.runtime import PipelineRuntime
from ..storage.file import FILE_WORKFLOW_PROFILE, FileStorage
from ..storage.locks import STATE_LOCK
from ..storage.protocol import Storage

PROFILE_ARTIFACT = FILE_WORKFLOW_PROFILE
PROFILE_ROOT = ".sdk-prompts-v1"


def _stamp(namespace: str | None) -> dict[str, Any] | None:
    return None if namespace is None else {"version": 1, "namespace": namespace}


def claim_profile(store: FileStorage, namespace: str) -> None:
    """Claim only a fresh SDK-owned directory. Never give old checkpoints a new identity."""
    stamp = _stamp(namespace)
    with store.state_lock():
        previous = store.read_artifact(PROFILE_ARTIFACT)
        if previous == stamp:
            return
        if previous is not None or any(p.name != STATE_LOCK for p in Path(store.run_dir).iterdir()):
            raise ValueError(
                "Refusing to adopt an existing book directory for a different prompt profile"
            )
        store.write_artifact(PROFILE_ARTIFACT, stamp)


def require_profile(store: Storage, namespace: str | None) -> None:
    if store.read_artifact(PROFILE_ARTIFACT) != _stamp(namespace):
        raise ValueError("Book storage belongs to a different SDK prompt profile")


class BookRuntime(PipelineRuntime):
    """Admit a custom client only to its stamped local store."""

    def __init__(
        self,
        config: Config,
        client: LLMClient,
        store: Storage,
        *,
        namespace: str | None,
        allow_glossary_notes: bool,
    ):
        self._namespace = namespace
        super().__init__(config, client, store, allow_glossary_notes=allow_glossary_notes)

    def _validate_isolated_store(self, store: Storage | None) -> None:
        if store is None or self._namespace is None:
            return super()._validate_isolated_store(store)
        require_profile(store, self._namespace)

    def _routing_plan(self) -> dict[str, Any]:
        if (external := self.client.model_state_key) is not None:
            return {"provider": "external", "model_revision": external}
        return super()._routing_plan()

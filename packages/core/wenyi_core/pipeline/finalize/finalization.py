"""Assembly finalization service.
AssemblyService exports monolingual/bilingual products from live state or immutable
snapshots and forwards format options.
Standalone assembly avoids the long run lock: capture a snapshot under the assembly/state
locks, release the short state lock before rendering, and validate source hashes before and
after. Full-workflow assembly uses live state under its existing run lock plus the assembly
lock to serialize output writers. A customized choice of what to translate applies to a
standalone export's snapshot, in memory: what is written follows it, the saved choice does not.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from wenyi_core.events import ProgressFn
from wenyi_core.files.export_paths import NumberedOutput, bilingual_out_path
from wenyi_core.files.source_hash import source_sha256
from wenyi_core.models.errors import ExportPartialError, ExportProductOutcome
from wenyi_core.storage import Storage
from wenyi_core.storage.run_store import ExportSnapshotStore

from ..run.language_policies import persist_plan
from ..run.selection import Select, select_paragraphs

if TYPE_CHECKING:
    from ..run.runtime import PipelineRuntime


class AssemblyService:
    """Domain service for live-state and read-only snapshot exports."""

    def __init__(self, runtime: PipelineRuntime):
        self._runtime = runtime

    def assemble_outputs(
        self,
        store: Storage,
        *,
        input_path: str,
        progress: ProgressFn | None,
        out_format: str | None,
        out_path: str | NumberedOutput | None,
        policy_store: Storage,
    ) -> tuple[str, list[str]]:
        """Generate every configured artifact from live state or a read-only snapshot.

        Every edition is planned and its language plan kept before any is written. Without
        ``out_format`` the state decides. Returns the format and the written paths.

        Every configured product is attempted even when an earlier one fails; when any
        product fails, ``ExportPartialError`` carries the per-product manifest so
        callers can report which outputs succeeded and which failed.
        """
        from wenyi_core import BookExport

        if progress:
            progress(0, 0, "progress.stage.assembling")
        out_cfg = self._runtime.config.output
        do_mono, do_bilingual = out_cfg.mono, out_cfg.bilingual
        if not do_mono and not do_bilingual:
            do_mono = True
        editions: dict[bool, BookExport] = {}
        for bilingual in ([False] if do_mono else []) + ([True] if do_bilingual else []):
            editions[bilingual] = BookExport(
                store,
                input_path,
                format=out_format,
                bilingual=bilingual,
                source_first=bilingual and out_cfg.bilingual_order == "source_first",
                preserve_source_style=bilingual and out_cfg.bilingual_preserve_source_style,
                about_page=out_cfg.about_page,
            )
        for edition in editions.values():
            persist_plan(policy_store, edition.policy)
        written_format = next(iter(editions.values())).format

        products: list[tuple[bool, str | None]] = []
        base = out_path.path if isinstance(out_path, NumberedOutput) else out_path
        if do_mono:
            products.append((False, base))
        if do_bilingual:
            products.append((True, bilingual_out_path(base) if base else None))
        timeout = self._runtime.config.pipeline.babeldoc_timeout
        outputs: list[str] = []
        outcomes: list[ExportProductOutcome] = []
        first_error: Exception | None = None
        for bilingual, product_out_path in products:
            label = "bilingual" if bilingual else "monolingual"
            write = partial(editions[bilingual].write, pdf_timeout=timeout)
            try:
                if isinstance(out_path, NumberedOutput) and product_out_path is not None:
                    editions[bilingual].check(product_out_path)
                    path = out_path.publish(
                        write,
                        bilingual=bilingual,
                        include_bilingual=do_bilingual,
                    )
                else:
                    path = write(product_out_path)
            except Exception as error:
                outcomes.append(
                    ExportProductOutcome(
                        label, written_format, error=str(error) or type(error).__name__
                    )
                )
                if first_error is None:
                    first_error = error
                continue
            outputs.append(path)
            outcomes.append(ExportProductOutcome(label, written_format, output=path))
        if first_error is not None:
            raise ExportPartialError(outcomes) from first_error
        return written_format, outputs

    def assemble_live(
        self,
        store: Storage,
        *,
        input_path: str,
        progress: ProgressFn | None,
        out_format: str | None,
        out_path: str | NumberedOutput | None,
    ) -> list[str]:
        """Export under the book run lock, adding the assembly lock to serialize output
        writers.
        """
        with store.assemble_lock():
            # Export rereads the source template; validate before and after to detect replacement during the run.
            self._runtime.ensure_store_source(store, input_path)
            out_format, outputs = self.assemble_outputs(
                store,
                input_path=input_path,
                progress=progress,
                out_format=out_format,
                out_path=out_path,
                policy_store=store,
            )
            self._runtime.ensure_store_source(store, input_path)
        self._runtime.log_event(store, "assembled", outputs=outputs, out_format=out_format)
        return outputs

    def assemble_snapshot(
        self,
        store: Storage,
        *,
        input_path: str,
        progress: ProgressFn | None,
        out_format: str | None,
        out_path: str | NumberedOutput | None,
    ) -> list[str]:
        """Capture an immutable snapshot under the assembly lock and validate source hashes
        around rendering.
        """
        with store.assemble_lock():
            snapshot: Any = store.create_export_snapshot(actual_sha256=source_sha256(input_path))
            if (select := self._runtime.customization.select) is not None:
                snapshot = _selected(snapshot, store.load_annotation_contexts(), select)
            self._runtime.apply_manifest_languages(snapshot.load_manifest())

            # The source may change while waiting for another export; validate again immediately before rendering.
            self._runtime.ensure_store_source(store, input_path)
            out_format, outputs = self.assemble_outputs(
                snapshot,
                input_path=input_path,
                progress=progress,
                out_format=out_format,
                out_path=out_path,
                policy_store=store,
            )
            # The source template is an export input; validate afterward so mid-render replacement cannot succeed.
            self._runtime.ensure_store_source(store, input_path)
        self._runtime.log_event(store, "assembled", outputs=outputs, out_format=out_format)
        return outputs


def _selected(
    snapshot: ExportSnapshotStore, registry: dict[str, Any] | None, select: Select
) -> ExportSnapshotStore:
    """Return the snapshot with the current choice marked on its chapters."""
    manifest = snapshot.load_manifest()
    chapters = {row["index"]: snapshot.load_chapter(row["index"]) for row in manifest["chapters"]}
    select_paragraphs(chapters.values(), registry, select)
    return ExportSnapshotStore(snapshot.run_dir, manifest, chapters)

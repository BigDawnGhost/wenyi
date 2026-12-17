"""Translation batches, resume, polishing, rolling context, glossary extraction and titles.
Use the prepared book synopsis while the caller holds the book lock. Process chapters and
batches serially. For each batch: translate, persist targets, align/persist annotations,
update context, append the batch event, extract/checkpoint glossary terms, update history,
then proceed.
At chapter end, perform fallback glossary extraction and publish model text plus done
through save_chapter_with_status. If targets exist without a glossary checkpoint, extract
missing terms without retranslating or overwriting targets.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from wenyi_core import PrecisionTranslator, TermNotes, TranslatedSegmentEvidence, join_text
from wenyi_core.config import PipelineConfig
from wenyi_core.events import ProgressFn, emit_progress
from wenyi_core.glossary import GlossaryStore
from wenyi_core.models import Chapter, GlossaryTerm, Segment
from wenyi_core.models.contexts import annotation_contexts_for_segments
from wenyi_core.storage import STATUS_DONE, Storage
from wenyi_core.text.tokens import render_recent_translations

from ..annotate.docx_styles import DocxStyleService
from .babeldoc_context import BabeldocContext
from .glossary_notes import GlossaryNotes
from .lookahead import Lookahead
from .precision import PrecisionBatchExecutor, PrecisionError
from .title_translation import TitleTranslationService
from .translation_batch import BatchPlan, BatchResult, TranslationBatchExecutor, resume_batches

if TYPE_CHECKING:
    from ..annotate.annotations import AnnotationService
    from ..run.runtime import PipelineRuntime


@dataclass
class _ChapterRun:
    """What one chapter's batches share while the book lock is held."""

    store: Storage
    glossary: Storage | GlossaryStore
    chapter: Chapter
    segments: list[Segment]
    policy: BabeldocContext | None
    lookahead: Lookahead
    style: str
    synopsis: str
    references: list[list[dict[str, str]]]
    notes: GlossaryNotes | None
    history: dict[tuple[int, int], TranslatedSegmentEvidence]
    source_corpus: str
    allow_empty: bool
    progress: ProgressFn | None
    done: int
    total: int
    extracted: set[str] = field(default_factory=set)
    noted: set[str] = field(default_factory=set)
    terms: list[GlossaryTerm] = field(default_factory=list)
    terms_changed: bool = False

    def report(self, phase: str = "") -> None:
        """Prefer the title so internal chapter numbering cannot contradict the book."""
        if self.progress is None:
            return
        title = (self.chapter.title or "").strip()
        label = title or f"progress.stage.chapter:{self.chapter.index + 1}"
        text = f"{label} · {phase}" if phase else label
        if title:
            emit_progress(
                self.progress, self.done, self.total, text, payload={"label_kind": "text"}
            )
        else:
            self.progress(self.done, self.total, text)


class TranslationService:
    """Domain service for body translation, glossary extraction and chapter/TOC titles."""

    def __init__(self, runtime: PipelineRuntime, annotations: AnnotationService):
        self._runtime = runtime
        self._annotations = annotations
        self._docx_styles = DocxStyleService(runtime)
        self._titles = TitleTranslationService(runtime.translator)
        self._batches = TranslationBatchExecutor(runtime.translator, runtime.polisher)
        self._precision = PrecisionBatchExecutor(
            runtime.client, runtime.config, runtime.customization.step(PrecisionTranslator)
        )

    def run(
        self,
        store: Storage,
        *,
        book_synopsis: str,
        only_chapter: int | None = None,
        progress: ProgressFn | None = None,
    ) -> Storage:
        """Translate chapters serially and persist usage/progress under the book lock.
        The caller restores languages, validates only_chapter and prepares the synopsis.
        This method performs body and title translation with restored context.
        """
        self._runtime.require_glossary_note_access()
        PipelineConfig.model_validate(self._runtime.config.pipeline.model_dump())
        manifest = store.load_manifest()
        glossary = store
        style = self._runtime.analyst.style_brief(store.load_analysis() or {})

        if only_chapter is not None:
            targets = [only_chapter]
            progress_chapters = targets
        else:
            targets = store.pending_chapters()
            progress_chapters = [chapter["index"] for chapter in manifest.get("chapters", [])]

        total, done = self.progress_counts(store, progress_chapters)
        translation_history, source_corpus, skipped = self.load_translation_inputs(store)
        annotation_context_registry = store.load_annotation_contexts()
        lookahead = Lookahead(store, annotation_context_registry)
        store.log_event(
            "translate_run_started",
            only_chapter=only_chapter,
            chapters=targets,
            total_segments=total,
        )
        try:
            for ci in targets:
                done = self.translate_chapter(
                    ci,
                    store,
                    glossary,
                    style,
                    book_synopsis,
                    translation_history=translation_history,
                    source_corpus=source_corpus,
                    annotation_context_registry=annotation_context_registry,
                    lookahead=lookahead,
                    progress=progress,
                    done=done,
                    total=total,
                )
                self._runtime.usage.flush(store, scope="chapter")
            # Translate chapter/TOC titles after the body; keep the original book title and use glossary names.
            if not store.pending_chapters():
                self._titles.run(store, glossary, progress=progress, skipped=skipped)
                self._annotations.repair_fallbacks(store, progress=progress)
        finally:
            self._runtime.usage.flush(store, scope="translate")
        if progress and total:
            progress(total, total, "progress.stage.translationDone")
        store.log_event("translate_run_finished", total_segments=total)
        return store

    @staticmethod
    def load_translation_inputs(
        store: Storage,
    ) -> tuple[dict[tuple[int, int], TranslatedSegmentEvidence], str, set[int]]:
        """Read chapters once to rebuild translated-history indices, concatenate the source
        corpus and find chapters a customization leaves out.
        """
        history: dict[tuple[int, int], TranslatedSegmentEvidence] = {}
        source_parts: list[str] = []
        skipped: set[int] = set()
        manifest = store.load_manifest()
        chapter_indices = sorted(
            chapter["index"]
            for chapter in manifest.get("chapters", [])
            if isinstance(chapter.get("index"), int)
        )
        for chapter_index in chapter_indices:
            chapter = store.load_chapter(chapter_index)
            if chapter.skipped:
                skipped.add(chapter_index)
            segments = chapter.text_segments
            source_parts.extend(segment.source for segment in segments)
            TranslationService.update_translation_history(history, chapter_index, 0, segments)
        return history, "\n".join(source_parts), skipped

    @staticmethod
    def update_translation_history(
        history: dict[tuple[int, int], TranslatedSegmentEvidence],
        chapter: int,
        start_index: int,
        segments: list[Segment],
    ) -> None:
        """Update the in-memory location index with the latest source/target batch."""
        for offset, segment in enumerate(segments):
            target = (segment.target or "").strip()
            if not target:
                continue
            segment_index = start_index + offset
            history[(chapter, segment_index)] = TranslatedSegmentEvidence(
                chapter=chapter,
                segment=segment_index,
                source=segment.source,
                target=target,
            )

    def progress_counts(self, store: Storage, chapter_indices: list[int]) -> tuple[int, int]:
        """Compute progress from batch checkpoints, starting resume at completed translation
        counts.
        Count a batch as done only when every target is not None (blank ``""`` counts). Counting
        partial batches early would duplicate completion counts if the batch reruns.
        """
        total = 0
        done = 0
        for ci in chapter_indices:
            chapter = store.load_chapter(ci)
            total += len(chapter.text_segments)
            for batch in self._chapter_batches(chapter):
                if all(segment.target is not None for segment in batch):
                    done += len(batch)
        return total, done

    def _chapter_batches(self, chapter: Chapter) -> list[list[Segment]]:
        """Apply source-specific boundaries without changing original text positions."""
        segments = chapter.text_segments
        policy = BabeldocContext.for_chapter(chapter)
        groups = policy.groups(segments) if policy is not None else [segments]
        return [
            batch
            for group in groups
            for batch in resume_batches(group, self._runtime.config.segment.max_tokens_per_batch)
        ]

    @staticmethod
    def _glossary_checkpoint_covers(checkpoints: set[str], start: int, count: int) -> bool:
        """Reuse completed extraction when BabelDOC role boundaries split an older batch."""
        ranges = []
        for key in checkpoints:
            match = re.fullmatch(r"(\d+):([1-9]\d*)", key)
            if match is not None:
                saved_start, saved_count = map(int, match.groups())
                ranges.append((saved_start, saved_start + saved_count))
        cursor = start
        for saved_start, saved_end in sorted(ranges):
            if saved_start <= cursor < saved_end:
                cursor = saved_end
                if cursor >= start + count:
                    return True
        return False

    def translate_chapter(
        self,
        ci: int,
        store: Storage,
        glossary: Storage | GlossaryStore,
        style: str,
        book_synopsis: str = "",
        *,
        translation_history: dict[tuple[int, int], TranslatedSegmentEvidence],
        source_corpus: str,
        annotation_context_registry: dict[str, Any] | None,
        lookahead: Lookahead | None = None,
        progress: ProgressFn | None = None,
        done: int = 0,
        total: int = 0,
        allow_empty_translations: bool = False,
    ) -> int:
        """Translate, polish, extract and persist one chapter; return the updated
        completed-paragraph count.

        Process batches serially, deriving context from the latest formal targets. This
        preserves pronoun, term and voice continuity between batches within a chapter.
        """
        with store.state_lock():
            chapter = store.load_chapter(ci)
            self._precision.recover_publications(store, chapter)
        if not chapter.text_segments:
            store.set_chapter_status(ci, STATUS_DONE)
            store.log_event("chapter_skipped", chapter=ci, reason="empty")
            return done
        run = _ChapterRun(
            store=store,
            glossary=glossary,
            chapter=chapter,
            segments=chapter.text_segments,
            policy=BabeldocContext.for_chapter(chapter),
            lookahead=lookahead or Lookahead(store, annotation_context_registry),
            style=style,
            synopsis=book_synopsis,
            references=self._references(chapter, annotation_context_registry),
            notes=(
                GlossaryNotes(
                    self._runtime.customization.step(TermNotes).from_config(
                        self._runtime.client, self._runtime.config
                    ),
                    store,
                    translation_history,
                )
                if self._runtime.config.pipeline.glossary_note_workers
                else None
            ),
            history=translation_history,
            source_corpus=source_corpus,
            allow_empty=allow_empty_translations,
            progress=progress,
            done=done,
            total=total,
        )
        # On resume, replace the preparation label before restoring terms or calling the model.
        run.report()
        run.extracted = store.completed_batch_glossary_keys(ci)
        run.terms = glossary.all_terms()
        start = 0
        for batch in self._chapter_batches(chapter):
            # Only None means not yet translated; a saved blank is finished work.
            if all(segment.target is not None for segment in batch):
                self._resume_batch(run, start, batch)
            else:
                self._translate_batch(run, start, batch)
            start += len(batch)
            # Persist each batch's usage immediately so a crash keeps completed work billed.
            self._runtime.usage.flush(store, scope="batch")
        self._finish_chapter(run)
        return run.done

    def _references(
        self, chapter: Chapter, registry: dict[str, Any] | None
    ) -> list[list[dict[str, str]]]:
        """Collect what each paragraph refers to; objects in the sentence are always needed."""
        references = annotation_contexts_for_segments(chapter.text_segments, registry)
        if self._runtime.customization.note_context:
            return references
        return [[item for item in items if "marker" in item] for items in references]

    def _resume_batch(self, run: _ChapterRun, start: int, batch: list[Segment]) -> None:
        """Reuse saved targets, catching up on alignment and terms an interruption skipped."""
        store, ci = run.store, run.chapter.index
        self._align_batch_context(store, run.chapter, run.segments, start, len(batch))
        key = store.batch_glossary_key(start, len(batch))
        if key in run.extracted or (
            run.policy is not None
            and self._glossary_checkpoint_covers(run.extracted, start, len(batch))
        ):
            summary = {"inserted": 0, "conflict": 0, "unchanged": 0, "updated": 0, "skipped": 1}
        else:
            summary = self.extract_batch_glossary(
                run.glossary,
                store,
                ci,
                start,
                batch,
                run.history,
                run.source_corpus,
                admission=run.notes,
            )
            run.extracted.add(key)
            run.terms_changed = True
        if run.notes is not None:
            run.noted.update(run.notes.maintain(ci, start, batch))
            run.terms_changed = True
        store.log_event(
            "batch_skipped",
            chapter=ci,
            start_index=start,
            count=len(batch),
            reason="already_translated",
            glossary_extraction=summary,
            segments=[
                {"index": start + i, "source": s.source, "target": s.target}
                for i, s in enumerate(batch)
            ],
        )
        run.report()

    def _translate_batch(self, run: _ChapterRun, start: int, batch: list[Segment]) -> None:
        """Translate, save, align and learn terms, in the order that survives interruption."""
        store, ci = run.store, run.chapter.index
        plan = self._plan_batch(run, start, batch)
        batch = self._save_batch(run, plan, batch)
        self._align_batch_context(store, run.chapter, run.segments, start, len(batch))
        store.log_event(
            "batch_translated",
            chapter=ci,
            start_index=start,
            count=len(batch),
            polished=self._runtime.config.pipeline.polish,
            translation_mode=self._runtime.config.pipeline.translation_mode,
            segments=[
                {"index": start + i, "source": s.source, "target": s.target}
                for i, s in enumerate(batch)
            ],
        )
        run.done += len(batch)
        run.report()
        # Targets are saved before extraction, so terms can never be ahead of the text.
        self.extract_batch_glossary(
            run.glossary,
            store,
            ci,
            start,
            batch,
            run.history,
            run.source_corpus,
            admission=run.notes,
        )
        if run.notes is not None:
            run.noted.update(run.notes.maintain(ci, start, batch))
        self.update_translation_history(run.history, ci, start, batch)
        run.extracted.add(store.batch_glossary_key(start, len(batch)))
        run.terms_changed = True

    def _plan_batch(self, run: _ChapterRun, start: int, batch: list[Segment]) -> BatchPlan:
        """Freeze everything one batch may see: terms, context, summaries and references."""
        if run.terms_changed:
            # Refresh lazily, in stable insertion order, only when another batch needs it.
            run.terms = run.glossary.all_terms()
            run.terms_changed = False
        end = start + len(batch)
        body = run.policy is None or run.policy.body[start]
        if not body:
            following = ""
        elif run.policy is None:
            following = run.lookahead.following(run.chapter.index, end)
        else:
            following = self.babeldoc_following(run.store, run.chapter, end, run.policy)
        return BatchPlan.capture(
            run.chapter.index,
            start,
            batch,
            run.terms,
            self.recent_context(run.store, run.chapter, start, run.policy) if body else "",
            run.style,
            run.synopsis if body else "",
            run.chapter.meta.get("source_digest", "") if body else "",
            run.references[start:end],
            following,
            allow_empty_translations=run.allow_empty,
        )

    def _save_batch(self, run: _ChapterRun, plan: BatchPlan, batch: list[Segment]) -> list[Segment]:
        """Translate the plan and persist it; return the batch's current segments."""
        store = run.store
        if self._runtime.config.pipeline.translation_mode != "three_draft_synthesis":
            result = self._batches.execute(plan, polish=self._runtime.config.pipeline.polish)
            targets = continue_slices(run.chapter, batch, result.targets, "target")
            before = continue_slices(
                run.chapter, batch, result.before_polish, "target_before_polish"
            )
            for segment, target, before_polish in zip(batch, targets, before):
                segment.target = target
                segment.target_before_polish = before_polish
            store.save_chapter(run.chapter)
            return batch

        def checkpoint_usage() -> None:
            self._runtime.usage.flush(store, scope="precision")

        result = self._precision.execute(
            plan,
            store,
            checkpoint=checkpoint_usage,
            progress=run.report if run.progress is not None else None,
        )
        # Precision publication reloads the chapter; later steps must use its segments.
        run.chapter = self.save_precision_batch(store, plan, result)
        run.segments = run.chapter.text_segments
        self._precision.mark_published(store, result)
        return run.segments[plan.start_index : plan.start_index + len(batch)]

    def _finish_chapter(self, run: _ChapterRun) -> None:
        """Look for terms that need the whole chapter, then publish it as done.

        Address, speech and fixed expressions often only become clear here. Final review reads
        the stable glossary after the entire book finishes translating.
        """
        store, ci = run.store, run.chapter.index
        summary = self._runtime.extractor.extract_and_store(
            run.glossary,
            "\n".join(s.source for s in run.segments),
            "\n".join(s.target or "" for s in run.segments),
            ci,
            history=run.history.values(),
            before=(ci, len(run.segments)),
            source_corpus=run.source_corpus,
            admit=run.notes.admit if run.notes is not None else None,
        )
        if run.notes is not None:
            run.notes.maintain(ci, 0, run.segments, exclude=run.noted)
        store.log_event("chapter_glossary_extracted", chapter=ci, summary=summary)
        store.save_chapter_with_status(run.chapter, STATUS_DONE)
        store.log_event(
            "chapter_done",
            chapter=ci,
            title=run.chapter.title,
            segment_count=len(run.segments),
        )

    def _align_batch_context(
        self,
        store: Storage,
        chapter: Chapter,
        segments: list[Segment],
        start: int,
        count: int,
    ) -> None:
        """Align formal targets before subsequent batches derive their context.

        Alignment handles touched logical paragraphs in source order, waiting for their
        final continuation. It can also update targets from earlier batches.
        """
        self._annotations.align_annotations_after_batch(
            chapter.index, chapter, start, count, store, segments=segments
        )
        self._docx_styles.align_styles_after_batch(
            chapter.index, chapter, start, count, store, segments=segments
        )

    @staticmethod
    def save_precision_batch(store: Storage, plan: BatchPlan, result: BatchResult) -> Chapter:
        """Merge accepted pending segments into a fresh chapter without losing manual edits."""
        with store.state_lock():
            publication = PrecisionBatchExecutor.prepared_publication(store, result)
            if (
                publication.get("segment_indices") != list(plan.segment_indices)
                or len(result.targets) != len(plan.sources)
                or len(result.before_polish) != len(plan.sources)
            ):
                raise PrecisionError("The precision publication index is not aligned to its batch")
            chapter = store.load_chapter(plan.chapter)
            segments = chapter.text_segments[
                plan.start_index : plan.start_index + len(plan.sources)
            ]
            if (
                tuple(segment.index for segment in segments) != plan.segment_indices
                or tuple(segment.source for segment in segments) != plan.sources
            ):
                raise PrecisionError("The precision batch source changed before publication")
            targets = continue_slices(chapter, segments, result.targets, "target")
            before = continue_slices(
                chapter, segments, result.before_polish, "target_before_polish"
            )
            published = zip(segments, targets, before, result.targets, result.before_polish)
            for segment, target, before_polish, model_target, model_before in published:
                # A publication interrupted before spaces were restored saved the model's text.
                saved = (segment.target, segment.target_before_polish)
                accepted = ((target, before_polish), (model_target, model_before))
                if segment.target is not None and saved not in accepted:
                    raise PrecisionError(
                        "The precision batch was edited before publication; saved candidates are retained"
                    )
            for segment, target, before_polish in zip(segments, targets, before):
                segment.target = target
                segment.target_before_polish = before_polish
            store.save_chapter(chapter)
            return chapter

    def extract_batch_glossary(
        self,
        glossary: Storage | GlossaryStore,
        store: Storage,
        chapter: int,
        start_index: int,
        batch,
        translation_history: dict[tuple[int, int], TranslatedSegmentEvidence],
        source_corpus: str,
        *,
        admission: GlossaryNotes | None = None,
    ) -> dict[str, int]:
        """Extract terms immediately after translating or resuming a batch for use by later
        chapter batches.
        """
        src_text = "\n".join(s.source for s in batch)
        tgt_text = "\n".join(s.target or "" for s in batch)
        summary = self._runtime.extractor.extract_and_store(
            glossary,
            src_text,
            tgt_text,
            chapter,
            history=translation_history.values(),
            before=(chapter, start_index),
            source_corpus=source_corpus,
            admit=admission.admit if admission is not None else None,
        )
        store.log_event(
            "batch_glossary_extracted",
            chapter=chapter,
            start_index=start_index,
            count=len(batch),
            summary=summary,
        )
        return summary

    def recent_context(
        self,
        store: Storage,
        chapter: Chapter,
        start: int,
        policy: BabeldocContext | None,
    ) -> str:
        """Read the translated prefix backward, loading preceding chapters only as needed.

        Formal chapters are the sole source of context on fresh and resumed runs. Chapter
        boundaries do not stop history; BabelDOC still filters layout noise and stops at headings.
        """

        def targets() -> Iterator[str | None]:
            if policy is not None:
                yield from reversed(policy.recent_targets(chapter.text_segments, start))
                if start and policy.sections[start - 1] != 0:
                    return
            else:
                yield from (segment.target for segment in reversed(chapter.text_segments[:start]))
            for previous in self._neighboring_chapters(store, chapter.index, following=False):
                segments = previous.text_segments
                previous_policy = BabeldocContext.for_chapter(previous)
                if previous_policy is None:
                    yield from (segment.target for segment in reversed(segments))
                else:
                    yield from reversed(previous_policy.recent_targets(segments, len(segments)))
                    if previous_policy.sections and previous_policy.sections[-1] != 0:
                        return

        return render_recent_translations(
            targets(), self._runtime.config.pipeline.rolling_context_tokens
        )

    def babeldoc_following(
        self,
        store: Storage,
        chapter: Chapter,
        end: int,
        policy: BabeldocContext,
    ) -> str:
        """Find the next prose of a BabelDOC PDF, whose chapters cut through running text.

        Its chapters come from contents pages, so the reference crosses them; layout labels
        and headings bound it instead. Other books use ``Lookahead``.
        """
        segments = chapter.text_segments
        if end <= 0 or not policy.body[end - 1]:
            return ""
        reference = policy.next_source(segments, end)
        if reference:
            return reference
        if policy.sections[-1] != policy.sections[end - 1]:
            return ""
        for following in self._neighboring_chapters(store, chapter.index, following=True):
            segments = following.text_segments
            following_policy = BabeldocContext.for_chapter(following)
            if following_policy is None:
                if segments:
                    return segments[0].source
            else:
                reference = following_policy.next_source(segments, 0)
                if reference:
                    return reference
                if any(following_policy.sections):
                    return ""
        return ""

    @staticmethod
    def _neighboring_chapters(
        store: Storage, chapter: int, *, following: bool
    ) -> Iterator[Chapter]:
        """Load neighboring chapters lazily in stable source order."""
        indices = sorted(
            row["index"]
            for row in store.load_manifest().get("chapters", [])
            if isinstance(row.get("index"), int)
            and (row["index"] > chapter if following else row["index"] < chapter)
        )
        for index in indices if following else reversed(indices):
            yield store.load_chapter(index)


def continue_slices(
    chapter: Chapter, segments: Sequence[Segment], targets: Sequence[str | None], field: str
) -> list[str | None]:
    """Give each continuation of a long paragraph the white space a model leaves out.

    The slices of a paragraph are translated as separate texts, so the space or line break
    where they meet is lost; ``join_text`` puts it back. It goes at the start of the
    continuation, because the slice before it may already be saved. ``field`` names where
    a slice outside ``segments`` keeps its text.
    """
    position = {id(segment): number for number, segment in enumerate(chapter.segments)}
    texts = {id(segment): target for segment, target in zip(segments, targets, strict=True)}
    result: list[str | None] = []
    for segment, target in zip(segments, targets, strict=True):
        number = position.get(id(segment), 0)
        if segment.cont and number > 0 and target:
            previous = chapter.segments[number - 1]
            before = texts.get(id(previous), getattr(previous, field))
            if before:
                joined = join_text([previous.source, segment.source], [before, target])
                target = joined[len(before) :]
        result.append(target)
    return result

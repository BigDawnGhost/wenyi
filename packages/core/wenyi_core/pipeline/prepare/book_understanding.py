"""Resumable chapter digests and whole-book synthesis, independent of runtime assembly."""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from wenyi_core import Analyst, chapter_texts
from wenyi_core.config import Config
from wenyi_core.events import ProgressFn
from wenyi_core.formats.documents import paragraph_units
from wenyi_core.i18n.policy.models import content_hash
from wenyi_core.llm.routing import inference_snapshot
from wenyi_core.models import Chapter
from wenyi_core.models.document import SKIP_META_KEY
from wenyi_core.storage import Storage

from ..run.runtime_usage import UsageCoordinator

_LOGGER = logging.getLogger(__name__)
_DIGEST_VERSION = 2
_DIGEST_OPERATION = "synopsis.chapter"
_SYNOPSIS_VERSION = 3
_SYNOPSIS_OPERATION = "synopsis.book"


def _chapter_sources(chapters: list[Chapter], registry: dict | None) -> dict[int, str]:
    """Read each chapter as ``Engine.summarize`` reads it: headings and prose, whole paragraphs.

    Paragraphs a customized workflow leaves out are not read.
    """
    units, chapter_of = [], {}
    for unit, slices in paragraph_units(chapters, registry):
        if not any(SKIP_META_KEY in piece.meta for piece in slices):
            units.append(unit)
            chapter_of[unit.group] = unit.meta["chapter"]
    return {chapter_of[group]: text for group, text in chapter_texts(units).items()}


def _digest_complete(chapter: Chapter) -> bool:
    """Only verified full-source digests satisfy preparation."""
    digest = chapter.meta.get("source_digest")
    return bool(
        isinstance(digest, str)
        and digest.strip()
        and chapter.meta.get("source_digest_complete") is True
        and chapter.meta.get("source_digest_version") == _DIGEST_VERSION
    )


def _read_cached_digest(store: Storage, key: str) -> str | None:
    saved = store.read_artifact(key)
    digest = saved.get("digest") if isinstance(saved, dict) else None
    return digest if isinstance(digest, str) and digest.strip() else None


class BookUnderstandingService:
    """Own prescan concurrency and cache identity, not initialization or model construction."""

    def __init__(self, config: Config, analyst: Analyst, usage: UsageCoordinator):
        self._config = config
        self._analyst = analyst
        self._usage = usage

    def ensure_understanding(
        self,
        store: Storage,
        progress: ProgressFn | None = None,
    ) -> str:
        """Prescan source chapters into chapter.meta digests and an analysis synopsis.
        Require digests for chapters with prose and reuse verified synopsis caches on resume.
        Return empty when book understanding is disabled or optional synopsis synthesis fails.
        """
        if not self._config.pipeline.book_understanding:
            store.log_event("book_understanding_skipped", reason="disabled")
            return ""
        manifest = store.load_manifest()
        chapters = manifest.get("chapters", [])

        loaded = [store.load_chapter(row.get("index", i)) for i, row in enumerate(chapters)]
        indexed = self._chapter_digests(store, loaded, progress)
        if not indexed:
            return ""
        digests = list(indexed.values())

        analysis = store.load_analysis() or {}
        # Characters and their voices come from the style analysis. Names stay in their
        # original spelling, so the synopsis does not depend on the glossary.
        style = self._analyst.style_brief(analysis)
        inputs = {
            "language_policy": self._config.language_policy("analysis").task_fingerprint(
                "book_synopsis"
            ),
            "chapters": [[index, digest] for index, digest in indexed.items()],
            "style": style,
            "source_lang": self._config.source_lang,
            "target_lang": self._config.target_lang,
            "routing": inference_snapshot(self._config.llm, (_SYNOPSIS_OPERATION,)),
        }
        fingerprint = hashlib.sha256(
            json.dumps(inputs, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        synopsis = analysis.get("book_synopsis", "")
        saved = analysis.get("book_synopsis_meta")
        if (
            isinstance(synopsis, str)
            and synopsis.strip()
            and isinstance(saved, dict)
            and saved.get("version") == _SYNOPSIS_VERSION
            and saved.get("inputs_sha256") == fingerprint
        ):
            return synopsis
        metadata = {"version": _SYNOPSIS_VERSION, "inputs_sha256": fingerprint}
        if progress:
            progress(0, 0, "progress.stage.synopsis")
        synopsis = self._analyst.book_synopsis(digests, style)
        if synopsis:
            analysis["book_synopsis"] = synopsis
            analysis["book_synopsis_meta"] = metadata
            store.save_analysis(analysis)
            store.log_event("book_synopsis_saved", synopsis=synopsis)
        else:
            store.log_event("book_synopsis_failed", reason="generation_failed")
            _LOGGER.warning(
                "Whole-book synopsis generation failed; translation continues with chapter digests. "
                "The synopsis will be retried on the next prepare/translate run."
            )
        return synopsis

    def ensure_chapter_digests(
        self,
        store: Storage,
        chapters: list[Chapter],
        progress: ProgressFn | None,
    ) -> list[str]:
        """Checkpoint all incurred requests even when prescan cannot finish."""
        return list(self._chapter_digests(store, chapters, progress).values())

    def _chapter_digests(
        self,
        store: Storage,
        chapters: list[Chapter],
        progress: ProgressFn | None,
    ) -> dict[int, str]:
        try:
            return self._build_chapter_digests(store, chapters, progress)
        finally:
            self._usage.flush(store, scope="prescan")

    def _build_chapter_digests(
        self,
        store: Storage,
        chapters: list[Chapter],
        progress: ProgressFn | None,
    ) -> dict[int, str]:
        """Prescan staged or initialized chapters and return their digests in source order."""
        # Persist results on the calling thread, preserving chapter-level resume and source order.
        loaded = {chapter.index: chapter for chapter in chapters}
        sources = _chapter_sources(chapters, store.load_annotation_contexts())
        policy = self._config.language_policy("analysis").task_fingerprint("chapter_digest")
        fingerprint = content_hash(
            [policy, inference_snapshot(self._config.llm, (_DIGEST_OPERATION,))]
        )
        source_hashes = {
            ci: hashlib.sha256(source.encode("utf-8")).hexdigest() for ci, source in sources.items()
        }

        def save_digest(ci: int, digest: str) -> None:
            chapter = loaded[ci]
            chapter.meta.update(
                source_digest=digest,
                source_digest_complete=True,
                source_digest_policy=fingerprint,
                source_digest_version=_DIGEST_VERSION,
                source_digest_sha256=source_hashes[ci],
            )
            store.save_chapter(chapter)

        cache_keys = {}
        todo = []
        for ci, source in sources.items():
            chapter = loaded[ci]
            source_hash = source_hashes[ci]
            if (
                _digest_complete(chapter)
                and chapter.meta.get("source_digest_sha256") == source_hash
                and chapter.meta.get("source_digest_policy") == fingerprint
            ):
                continue

            key_hash = content_hash([_DIGEST_VERSION, source_hash, fingerprint])
            key = f"preparation/digests/{key_hash}.json"
            digest = _read_cached_digest(store, key)
            if digest is None:
                cache_keys[ci] = key
                todo.append((ci, source))
            else:
                save_digest(ci, digest)

        failed: list[int] = []
        error: Exception | None = None
        if todo:
            store.log_event(
                "book_understanding_chapter_digest_started",
                chapters=[ci for ci, _ in todo],
                workers=max(1, self._config.pipeline.prescan_concurrency),
            )
            workers = max(1, self._config.pipeline.prescan_concurrency)
            label = "progress.stage.prescan"
            if progress:
                progress(0, len(todo), label)
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {ex.submit(self._analyst.digest_chapter, src): ci for ci, src in todo}
                for n_done, fut in enumerate(as_completed(futs), 1):
                    ci = futs[fut]
                    try:
                        digest = fut.result().strip()
                    except Exception as exc:
                        # Drain submitted work and save successes before propagating failures.
                        error = error or exc
                        digest = ""
                    if digest:
                        store.write_artifact(cache_keys[ci], {"digest": digest})
                        save_digest(ci, digest)
                        store.log_event(
                            "book_understanding_chapter_digest_saved", chapter=ci, digest=digest
                        )
                    else:
                        failed.append(ci)
                        store.log_event("book_understanding_chapter_digest_failed", chapter=ci)
                    if progress:
                        progress(n_done, len(todo), label)

        if error is not None:
            raise error
        if failed:
            indices = ", ".join(str(ci) for ci in sorted(failed))
            raise ValueError(
                f"Chapter digests could not be generated for chapters: {indices}. "
                "Retry prepare/translate; completed digests have been saved."
            )

        # Assemble in manifest chapter order, independent of worker completion order.
        return {ci: loaded[ci].meta["source_digest"] for ci in sources}

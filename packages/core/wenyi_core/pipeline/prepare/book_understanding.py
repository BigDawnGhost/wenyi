"""Resumable chapter digests and whole-book synthesis, independent of runtime assembly."""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from ...agents.analyzer import Analyzer
from ...agents.synopsis import Synopsizer
from ...config import Config
from ...events import ProgressFn
from ...i18n.policy.models import content_hash
from ...llm.routing import inference_snapshot
from ...models.document import Chapter
from ...models.glossary import GlossaryTerm, normalize_gender
from ...storage.protocol import Storage
from ..run.runtime_usage import UsageCoordinator

_LOGGER = logging.getLogger(__name__)
_DIGEST_VERSION = 2
_DIGEST_OPERATION = "synopsis.chapter"
_SYNOPSIS_VERSION = 3
_SYNOPSIS_OPERATION = "synopsis.book"


def _synopsis_mappings(matched: list[GlossaryTerm]) -> dict[str, list[str]]:
    """Keep the rendered ``[target, type, gender]`` fields for terms matched in chapter digests."""
    return {
        term.source: [term.target, term.type, normalize_gender(term.gender)] for term in matched
    }


def _mappings_unchanged(saved: object, current: dict[str, list[str]]) -> bool:
    """Accept added terms and non-rendered edits, not changed target/type/gender or removed terms."""
    return isinstance(saved, dict) and all(
        current.get(source) == fields for source, fields in saved.items()
    )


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

    def __init__(
        self, config: Config, synopsizer: Synopsizer, analyzer: Analyzer, usage: UsageCoordinator
    ):
        self._config = config
        self._synopsizer = synopsizer
        self._analyzer = analyzer
        self._usage = usage

    def ensure_understanding(
        self,
        store: Storage,
        progress: ProgressFn | None = None,
    ) -> str:
        """Prescan source chapters into chapter.meta digests and an analysis synopsis.
        Require digests for nonempty chapters and reuse verified synopsis caches on resume.
        Return empty when book understanding is disabled or optional synopsis synthesis fails.
        """
        if not self._config.pipeline.book_understanding:
            store.log_event("book_understanding_skipped", reason="disabled")
            return ""
        manifest = store.load_manifest()
        chapters = manifest.get("chapters", [])

        loaded = [store.load_chapter(row.get("index", i)) for i, row in enumerate(chapters)]
        digests = self.ensure_chapter_digests(store, loaded, progress)
        if not digests:
            return ""

        analysis = store.load_analysis() or {}
        terms = sorted(store.all_terms(), key=lambda term: term.source)
        matched = store.terms_in(terms, "\n".join(digests))
        mappings = _synopsis_mappings(matched)
        inputs = {
            "language_policy": self._config.language_policy("analysis").task_fingerprint(
                "book_synopsis"
            ),
            "chapters": [
                [chapter.index, chapter.meta["source_digest"]]
                for chapter in loaded
                if chapter.text_segments
            ],
            # Glossary-derived character lines are excluded here; digest-matched mappings
            # (including normalized gender) are bound separately through the snapshot artifact.
            "style": self._analyzer.style_brief(analysis, terms=[]),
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
            and isinstance(saved.get("glossary"), str)
            and _mappings_unchanged(store.read_artifact(saved["glossary"]), mappings)
        ):
            return synopsis
        snapshot = "preparation/synopsis-glossary/" + content_hash(mappings) + ".json"
        metadata = {
            "version": _SYNOPSIS_VERSION,
            "inputs_sha256": fingerprint,
            "glossary": snapshot,
        }
        if progress:
            progress(0, 0, "progress.stage.synopsis")
        style = self._analyzer.style_brief(analysis, terms=matched)
        synopsis = self._synopsizer.book_synopsis(digests, style, glossary=matched)
        if synopsis:
            # The snapshot is derived state; write it before the analysis that references it.
            store.write_artifact(snapshot, mappings)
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
        try:
            return self._build_chapter_digests(store, chapters, progress)
        finally:
            self._usage.flush(store, scope="prescan")

    def _build_chapter_digests(
        self,
        store: Storage,
        chapters: list[Chapter],
        progress: ProgressFn | None,
    ) -> list[str]:
        """Prescan staged or initialized chapters and return digests in source order."""
        # Persist results on the calling thread, preserving chapter-level resume and source order.
        loaded = {chapter.index: chapter for chapter in chapters}
        sources = {
            ci: "\n".join(s.source for s in ch.text_segments)
            for ci, ch in loaded.items()
            if ch.text_segments
        }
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
                futs = {ex.submit(self._synopsizer.digest_chapter, src): ci for ci, src in todo}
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
        return [loaded[ci].meta["source_digest"] for ci in sources]

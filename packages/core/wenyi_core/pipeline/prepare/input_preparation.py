"""Model-free source parsing and validated source artifacts.

Callers own the book run lock while parsing or publishing artifacts. A parsed
document is not an initialized translation and never changes derived state.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from wenyi_core import book_title
from wenyi_core.config import Config
from wenyi_core.events import ProgressFn
from wenyi_core.files.source_hash import cached_epub_source, source_sha256
from wenyi_core.formats.ingest.segmenter import load_document
from wenyi_core.formats.markup.objects import OBJECT_SCHEMA_VERSION
from wenyi_core.models import Document
from wenyi_core.models.document import (
    MINERU_EPUB_DIGEST,
    uses_epub_template,
    validate_pdf_source_format,
)
from wenyi_core.storage import Storage
from wenyi_core.storage.run_store import resolve_file_run_dir


def ingest_config(config: Config) -> dict[str, Any]:
    """Fingerprint the parsing inputs shared by preview and initialization."""
    return {
        "source_lang": config.source_lang,
        "target_lang": config.target_lang,
        "max_tokens_per_segment": config.segment.max_tokens_per_segment,
        "pdf_backend": config.pipeline.pdf_backend,
        "babeldoc_bridge_url": config.pipeline.babeldoc_bridge_url,
        "babeldoc_pages": config.pipeline.babeldoc_pages,
        "babeldoc_timeout": config.pipeline.babeldoc_timeout,
    }


def load_parsed_document(
    storage: Storage, input_path: str, config: Config, *, actual_sha256: str | None = None
) -> Document | None:
    """Return source chapters only when their content and parsing settings match."""
    cached = storage.read_artifact("parsed_document.json")
    if not isinstance(cached, dict):
        return None
    digest = actual_sha256 or source_sha256(input_path)
    if cached.get("source_sha256") != digest or cached.get("ingest_config") != ingest_config(
        config
    ):
        return None
    document = Document.model_validate(cached["document"])
    if (
        os.path.splitext(input_path)[1].lower() == ".pdf"
        and config.pipeline.pdf_backend == "mineru"
    ):
        if MINERU_EPUB_DIGEST not in document.meta:
            return None
        cached_epub_source(storage.source_dir, digest, document.meta[MINERU_EPUB_DIGEST])
        document.fmt = "pdf"
    if (
        uses_epub_template(document.fmt, document.meta)
        and document.meta.get("epub_objects") != OBJECT_SCHEMA_VERSION
    ):
        return None
    document.source_path = input_path
    return document


def require_resumable(storage: Storage) -> None:
    """Refuse saved state that this version cannot continue; the caller holds the book lock.

    A MinerU project also needs the derived EPUB its anchors came from, so a missing or changed
    cache stops the run before it pays for more work.
    """
    manifest = storage.load_manifest()
    validate_pdf_source_format(manifest)
    meta = manifest.get("meta") or {}
    if not uses_epub_template(manifest.get("fmt"), meta):
        return
    if MINERU_EPUB_DIGEST in meta:
        cached_epub_source(storage.source_dir, manifest["source_sha256"], meta[MINERU_EPUB_DIGEST])
    if meta.get("epub_objects") != OBJECT_SCHEMA_VERSION:
        raise ValueError(
            "This project was saved by Wenyi before 1.5.6, without protected-object metadata. "
            "Re-import the book as a new project."
        )


def parse_document(
    storage: Storage,
    input_path: str,
    config: Config,
    *,
    expected_sha256: str | None = None,
    progress: ProgressFn | None = None,
    mineru_token_resolver: Callable[[], str | None] | None = None,
) -> Document:
    """Parse or reuse source chapters; the caller holds the book run lock."""
    digest = source_sha256(input_path)
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("Source changed during parsing; ensure the file is stable and retry.")
    if storage.exists():
        storage.ensure_source_identity(input_path, actual_sha256=digest)
        manifest = storage.load_manifest()
        validate_pdf_source_format(manifest)
        if os.path.splitext(input_path)[1].lower() == ".pdf":
            meta = manifest.get("meta") or {}
            saved_mineru = MINERU_EPUB_DIGEST in meta
            if saved_mineru != (config.pipeline.pdf_backend == "mineru"):
                raise ValueError(
                    "Changing the PDF parser requires importing the PDF as a new project."
                )
            if saved_mineru:
                cached_epub_source(storage.source_dir, digest, meta[MINERU_EPUB_DIGEST])
    cached = load_parsed_document(storage, input_path, config, actual_sha256=digest)
    if cached is not None:
        document = cached
    else:
        if progress:
            progress(0, 0, "progress.stage.parsing")
        pipeline = config.pipeline
        document = load_document(
            input_path,
            config.source_lang,
            config.target_lang,
            split_segments=config.segment.max_tokens_per_segment,
            cache_dir=storage.source_dir,
            source_hash=digest,
            pdf_backend=pipeline.pdf_backend,
            babeldoc_bridge_url=pipeline.babeldoc_bridge_url,
            babeldoc_pages=pipeline.babeldoc_pages,
            babeldoc_timeout=pipeline.babeldoc_timeout,
            mineru_token_resolver=mineru_token_resolver,
        )
    if source_sha256(input_path) != digest:
        raise ValueError("Source changed during parsing; ensure the file is stable and retry.")
    if cached is None:
        storage.write_artifact(
            "parsed_document.json",
            {
                "source_sha256": digest,
                "ingest_config": ingest_config(config),
                "document": document.model_dump(mode="json"),
            },
        )
    return document


def locate_input_storage(
    input_path: str,
    config: Config,
    storage_factory: Callable[[str], Storage],
    *,
    progress: ProgressFn | None = None,
) -> tuple[Storage, str]:
    """Resolve local state before constructing a store that may create directories."""
    run_dir, digest = locate_input_run(input_path, config, progress=progress)
    return storage_factory(run_dir), digest


def locate_input_run(
    input_path: str, config: Config, *, progress: ProgressFn | None = None
) -> tuple[str, str]:
    """Locate CLI state using the filename or metadata title, without parsing chapters."""
    if progress:
        progress(0, 0, "progress.stage.locateSource")
    digest = source_sha256(input_path)
    title = book_title(input_path)
    if source_sha256(input_path) != digest:
        raise ValueError("Source changed during parsing; ensure the file is stable and retry.")
    run_dir = resolve_file_run_dir(
        config.state_dir,
        title,
        config.target_lang,
        source_lang=config.source_lang,
        actual_sha256=digest,
    )
    return run_dir, digest

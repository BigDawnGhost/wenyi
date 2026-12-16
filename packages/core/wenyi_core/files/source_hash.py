"""Content hash that binds persisted state and caches to one source file."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path


def source_sha256(path: str | Path) -> str:
    """Stream source SHA-256 calculation without loading the whole book into memory."""
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _valid_digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def pdf_cache_epub_path(cache_dir: str, source_hash: str) -> Path:
    """Locate the EPUB that MinerU made from the PDF with this hash."""
    if not _valid_digest(source_hash):
        raise ValueError("Invalid source SHA-256 format")
    return Path(cache_dir) / source_hash / "converted.epub"


def cached_epub_source(cache_dir: str, source_hash: str, expected_digest: object) -> str:
    """Resolve the exact derived source used to establish the saved EPUB anchors."""
    cached = pdf_cache_epub_path(cache_dir, source_hash)
    if (
        not _valid_digest(expected_digest)
        or not cached.is_file()
        or source_sha256(cached) != expected_digest
    ):
        raise ValueError(
            "MinerU source EPUB is missing or changed. Restore the original cache or re-import the PDF as a new project."
        )
    return str(cached)

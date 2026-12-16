"""Core Document, Chapter and Segment models.
Segment is the smallest alignable/backfillable translation unit, usually a paragraph or
heading. Send batches of segments to the model and require an equal-length translation array
to detect alignment errors and prevent missing paragraphs.
Use Pydantic v2 for validation, serialization and deep copies.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

# Segment kinds.
KIND_TEXT = "text"
KIND_HEADING = "heading"
MINERU_EPUB_DIGEST = "mineru_epub_sha256"
# The EPUB reader records this as ``meta["epub_objects"]`` once paragraphs carry their
# protected objects (formulas, images, ruby); state without it predates Wenyi 1.5.6.
OBJECT_SCHEMA_VERSION = 1
# Present on paragraphs a customized workflow leaves in the source language.
SKIP_META_KEY = "skip_translation"


def uses_epub_template(fmt: object, meta: object) -> bool:
    """The uploaded format and the backfill template need not be the same."""
    return fmt == "epub" or (fmt == "pdf" and isinstance(meta, dict) and MINERU_EPUB_DIGEST in meta)


def supports_pdf_export(manifest: dict) -> bool:
    """Only persisted BabelDOC state can be filled back into the original PDF layout."""
    raw_meta = manifest.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    return meta.get("pdf_export") == "babeldoc" or bool(meta.get("babeldoc"))


def validate_pdf_source_format(manifest: dict) -> None:
    """Require re-import for projects whose only template was a MinerU HTML export."""
    if (
        manifest.get("fmt") == "pdf"
        and not uses_epub_template("pdf", manifest.get("meta"))
        and not supports_pdf_export(manifest)
    ):
        raise ValueError(
            "This MinerU project uses the retired HTML format. Re-import the PDF as a new project."
        )


class Segment(BaseModel):
    """One translatable unit."""

    index: int  # Zero-based index within the chapter.
    source: str  # Source text.
    kind: str = KIND_TEXT  # text | heading
    target: str | None = None  # Target text, populated after translation/polishing.
    target_before_polish: str | None = (
        None  # Translation before polishing, or None when polishing is disabled.
    )
    anchor: str | None = None  # Backfill anchor; EPUB uses a placeholder ID.
    resource_href: str | None = None  # EPUB physical XHTML resource containing this segment.
    cont: bool = False  # Continuation of a split long paragraph; merge back during export instead of creating a paragraph.
    meta: dict[str, Any] = Field(default_factory=dict)


class Chapter(BaseModel):
    """A chapter: ordered segments and structural information for backfill."""

    index: int  # Zero-based chapter index within the book.
    title: str = ""
    segments: list[Segment] = Field(default_factory=list)
    href: str | None = None  # Physical resource where the chapter begins.
    template: str | None = None  # HTML/PDF backfill template with placeholders.
    meta: dict[str, Any] = Field(default_factory=dict)

    @property
    def text_segments(self) -> list[Segment]:
        """Nonempty segments that need translation."""
        return [s for s in self.segments if s.source.strip() and SKIP_META_KEY not in s.meta]

    @property
    def skipped(self) -> bool:
        """Whether a customized workflow leaves out everything in this chapter."""
        return not self.text_segments and any(SKIP_META_KEY in s.meta for s in self.segments)


class Document(BaseModel):
    """A complete book."""

    title: str = ""
    source_lang: str
    target_lang: str
    fmt: str  # Original input format, not the format of a derived template.
    source_path: str = ""
    chapters: list[Chapter] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

"""Wenyi's translation engine: building blocks for your own translation workflow.

An Engine knows the models and the languages, a project file remembers finished work, and
everything in between is ordinary Python::

    import wenyi_core as wy

    engine = wy.Engine("deepseek", "en", "zh")
    project = engine.open("book.wenyi", "book.epub")
    for batch in project.pending("translate"):
        batch.save(engine.translate(batch))
    project.write("book.zh.epub")

The engine only sees units of text. ``read`` and ``write`` cover the formats Wenyi knows; units
of your own work the same way for any other.

The names exported here are experimental and may still change.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .concurrency import parallel
    from .editing.book import BookWorkspace
    from .editing.epub import Epub, TocEntry
    from .engine import Engine
    from .errors import WenyiError
    from .formats.book_export import BookExport
    from .formats.documents import read, write
    from .formats.pdf_bridge.settings import PdfBridge
    from .llm.connection import Model, Reply
    from .llm.retrying import ProviderRequestError
    from .pipeline.workflow import BookResult, BookWorkflow
    from .project import Batch, Project
    from .steps.aligner import Aligner
    from .steps.analyst import Analyst, detect_language
    from .steps.base import ModelStep
    from .steps.customization import Prompt, Readings
    from .steps.polisher import Polisher
    from .steps.precision import PrecisionError, PrecisionInputs, PrecisionTranslator
    from .steps.reviewer import (
        EvidenceReviewer,
        Issue,
        ProvisionalPatch,
        Reviewer,
        ReviewFixerProtocolError,
        ReviewOutputError,
        Reviser,
    )
    from .steps.terms import (
        Glossary,
        NoteWindow,
        Term,
        TermExtractor,
        TermNotes,
        TranslatedSegmentEvidence,
    )
    from .steps.translator import Draft, TitleOutputError, TranslationError, Translator
    from .text.editor import Editor, Edits, Match, TextChange
    from .text.richtext import (
        OBJECT_CHAR,
        Placeholder,
        RichText,
        RichTextBuilder,
        Span,
        TextRun,
        protect,
    )
    from .text.sampling import sample_text
    from .text.tokens import join_text, split_text
    from .text.units import Unit, chapter_texts

__all__ = [
    "Aligner",
    "Analyst",
    "Batch",
    "BookExport",
    "BookResult",
    "BookWorkflow",
    "BookWorkspace",
    "Draft",
    "Editor",
    "Edits",
    "Engine",
    "Epub",
    "EvidenceReviewer",
    "Glossary",
    "Issue",
    "Match",
    "Model",
    "ModelStep",
    "NoteWindow",
    "OBJECT_CHAR",
    "PdfBridge",
    "Placeholder",
    "Polisher",
    "PrecisionError",
    "PrecisionInputs",
    "PrecisionTranslator",
    "Project",
    "Prompt",
    "ProviderRequestError",
    "ProvisionalPatch",
    "Readings",
    "Reply",
    "ReviewFixerProtocolError",
    "ReviewOutputError",
    "Reviewer",
    "Reviser",
    "RichText",
    "RichTextBuilder",
    "Span",
    "Term",
    "TermExtractor",
    "TermNotes",
    "TextChange",
    "TextRun",
    "TitleOutputError",
    "TocEntry",
    "TranslatedSegmentEvidence",
    "TranslationError",
    "Translator",
    "Unit",
    "WenyiError",
    "book_title",
    "chapter_texts",
    "detect_language",
    "join_text",
    "parallel",
    "protect",
    "read",
    "sample_text",
    "split_text",
    "write",
]

# Importing any submodule runs this file first. Resolving names on demand keeps commands
# that use only a few of them from loading model clients at startup.
_EXPORTS = {
    "Aligner": "steps.aligner",
    "Analyst": "steps.analyst",
    "Batch": "project",
    "BookExport": "formats.book_export",
    "BookResult": "pipeline.workflow",
    "BookWorkflow": "pipeline.workflow",
    "BookWorkspace": "editing.book",
    "Draft": "steps.translator",
    "Editor": "text.editor",
    "Edits": "text.editor",
    "Engine": "engine",
    "Epub": "editing.epub",
    "EvidenceReviewer": "steps.reviewer",
    "Glossary": "steps.terms",
    "Issue": "steps.reviewer",
    "Match": "text.editor",
    "Model": "llm.connection",
    "ModelStep": "steps.base",
    "NoteWindow": "steps.terms",
    "OBJECT_CHAR": "text.richtext",
    "PdfBridge": "formats.pdf_bridge.settings",
    "Placeholder": "text.richtext",
    "Polisher": "steps.polisher",
    "PrecisionError": "steps.precision",
    "PrecisionInputs": "steps.precision",
    "PrecisionTranslator": "steps.precision",
    "Project": "project",
    "Prompt": "steps.customization",
    "ProviderRequestError": "llm.retrying",
    "ProvisionalPatch": "steps.reviewer",
    "Readings": "steps.customization",
    "Reply": "llm.connection",
    "ReviewFixerProtocolError": "steps.reviewer",
    "ReviewOutputError": "steps.reviewer",
    "Reviewer": "steps.reviewer",
    "Reviser": "steps.reviewer",
    "RichText": "text.richtext",
    "RichTextBuilder": "text.richtext",
    "Span": "text.richtext",
    "Term": "steps.terms",
    "TermExtractor": "steps.terms",
    "TermNotes": "steps.terms",
    "TextChange": "text.editor",
    "TextRun": "text.richtext",
    "TitleOutputError": "steps.translator",
    "TocEntry": "editing.epub",
    "TranslatedSegmentEvidence": "steps.terms",
    "TranslationError": "steps.translator",
    "Translator": "steps.translator",
    "Unit": "text.units",
    "WenyiError": "errors",
    "book_title": "formats.documents",
    "chapter_texts": "text.units",
    "detect_language": "steps.analyst",
    "join_text": "text.tokens",
    "parallel": "concurrency",
    "protect": "text.richtext",
    "read": "formats.documents",
    "sample_text": "text.sampling",
    "split_text": "text.tokens",
    "write": "formats.documents",
}


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})

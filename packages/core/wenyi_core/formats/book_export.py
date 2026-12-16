"""Write the saved state of the built-in workflow, one edition at a time.

``write`` in documents.py reads the original again and fills in units. A workflow that keeps
book state, such as the built-in one or a copy of it, writes that state instead, through the
same writers.
"""

from __future__ import annotations

from os import PathLike, fspath
from typing import Literal

from ..i18n.policy.models import PolicyPlan
from ..models.document import validate_pdf_source_format
from .assemble import policy as _policy
from .assemble import writer as _writer
from .assemble.export_view import AssembleStore
from .assemble.writer_common import _OUT_EXT, default_output_format


class BookExport:
    """One edition of a saved book, decided before anything is written.

    ``state`` is book state of the built-in workflow, or a snapshot of it, and ``original`` is
    the file it was read from. Without ``format`` the state decides: HTML and DOCX stay as they
    are, a PDF read with a bridge becomes a PDF, and anything else an EPUB. Creating an export
    reads the whole state and writes nothing, so an impossible choice fails before any file
    exists.
    """

    def __init__(
        self,
        state: AssembleStore,
        original: str | PathLike[str],
        *,
        format: str | None = None,
        bilingual: bool = False,
        source_first: bool = False,
        preserve_source_style: bool = False,
        about_page: bool = True,
    ) -> None:
        manifest = state.load_manifest()
        validate_pdf_source_format(manifest)
        if format is None:
            format = default_output_format(manifest)
        elif format not in _OUT_EXT:
            supported = " / ".join(_OUT_EXT)
            raise ValueError(f"Unsupported output format: {format} (supported: {supported})")
        self._state = state
        self._original = fspath(original)
        self._format = format
        self._bilingual = bilingual
        self._order: Literal["target_first", "source_first"] = (
            "source_first" if source_first else "target_first"
        )
        self._preserve_source_style = preserve_source_style
        self._about_page = about_page
        # Through the modules, so that replacing a writer function replaces it for every caller.
        self._policy = _policy.export_plan(
            state,
            format,
            bilingual=bilingual,
            order=self._order,
            preserve_source_style=preserve_source_style,
            about_page=about_page,
        )

    @property
    def format(self) -> str:
        """The format that will be written, such as ``"epub"``."""
        return self._format

    @property
    def policy(self) -> PolicyPlan:
        """The language plan of this edition, which identifies it together with the state."""
        return self._policy

    def check(self, destination: str | PathLike[str]) -> None:
        """Raise ``ValueError`` if ``destination`` is the original or a file made from it."""
        manifest = self._state.load_manifest()
        _writer.validate_output_path(self._state, manifest, self._original, fspath(destination))

    def write(
        self, destination: str | PathLike[str] | None = None, *, pdf_timeout: float = 600.0
    ) -> str:
        """Write the edition and return its path.

        Without ``destination`` it goes to ``output/`` beside the original, as
        ``book.zh.epub`` or ``book.zh-bi.epub``. ``pdf_timeout`` limits how many seconds the
        bridge may take to write a PDF.
        """
        return _writer.assemble(
            self._state,
            self._original,
            out_path=None if destination is None else fspath(destination),
            out_format=self._format,
            bilingual=self._bilingual,
            order=self._order,
            preserve_source_style=self._preserve_source_style,
            about_page=self._about_page,
            babeldoc_timeout=pdf_timeout,
            language_policy=self._policy,
        )

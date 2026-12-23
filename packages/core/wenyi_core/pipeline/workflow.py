"""The built-in book workflow as one object, with the parts you want to change.

It is the same workflow the Wenyi applications run, including its resumable state. Use the
single steps instead when you want to decide the order of work yourself.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from os import PathLike, fspath
from pathlib import Path
from typing import Any

from wenyi_core import Engine, ModelStep, Unit
from wenyi_core.config import Config, OutputConfig, PipelineConfig
from wenyi_core.events import ProgressFn
from wenyi_core.llm.configuration import LLMConfig
from wenyi_core.storage import Storage

from .customization import BookCustomization
from .orchestrator import Orchestrator

_FORMATS = {
    ".docx": "docx",
    ".epub": "epub",
    ".htm": "html",
    ".html": "html",
    ".markdown": "markdown",
    ".md": "markdown",
    ".pdf": "pdf",
    ".txt": "txt",
}


@dataclass(frozen=True)
class BookResult:
    """What a workflow run produced.

    ``files`` are the documents written. ``issues`` are the review findings that remain, with
    their chapter, paragraph, detail and suggestion.
    """

    files: tuple[Path, ...] = ()
    issues: tuple[dict[str, Any], ...] = ()


class BookWorkflow:
    """Prepare, translate, polish, review and export a whole book.

    Models, languages, prompts, genre and readings are those of the ``engine``. ``folder`` keeps
    all progress: run the same call again to continue, or to pick up changed choices for what is
    not translated yet; a changed ``select`` also decides again what translated text is written.
    ``select``, ``note_context`` and ``steps`` are explained in
    BookCustomization. Further keywords are settings of the ``pipeline`` section in the
    configuration reference, such as ``polish=False``, ``review=False`` or
    ``translation_mode="three_draft_synthesis"``.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        folder: str | PathLike[str],
        select: Callable[[Unit], bool] | None = None,
        note_context: bool = True,
        steps: Mapping[type[ModelStep], type[ModelStep]] | None = None,
        **settings: Any,
    ) -> None:
        routes = getattr(engine.llm, "config", None)
        if not isinstance(routes, LLMConfig):
            raise TypeError("The workflow needs an engine with named models")
        pipeline = PipelineConfig(**settings)
        precise = pipeline.translation_mode == "three_draft_synthesis"
        self._llm = engine.llm
        self._customization = BookCustomization(
            select,
            engine.prompt_overrides(precise=precise),
            engine.readings,
            note_context,
            steps or {},
        )
        self._config = Config(
            source_lang=engine.source,
            target_lang=engine.target,
            llm=routes,
            pipeline=pipeline,
            state_dir=fspath(folder),
        )
        self._config.set_prompt_genre(engine.genre)
        self._start()  # Report unusable choices now, not after hours of preparation.

    def run(
        self,
        source: str | PathLike[str],
        destination: str | PathLike[str],
        *,
        bilingual: bool = False,
        progress: ProgressFn | None = None,
    ) -> BookResult:
        """Do everything that is still to do and write the result."""
        out_format, out_path = _output(destination)
        return _result(
            self._start(bilingual).run_all(
                fspath(source), progress=progress, out_format=out_format, out_path=out_path
            )
        )

    def translate(self, source: str | PathLike[str], *, progress: ProgressFn | None = None) -> None:
        """Prepare and translate only."""
        self._start().run(fspath(source), progress=progress)

    def review(
        self, source: str | PathLike[str], *, progress: ProgressFn | None = None
    ) -> BookResult:
        """Review a completely translated book and, unless ``review_autofix=False``, correct it."""
        return _result(self._start().run_review(fspath(source), progress=progress))

    def export(
        self,
        source: str | PathLike[str],
        destination: str | PathLike[str],
        *,
        bilingual: bool = False,
    ) -> BookResult:
        """Write the current state, finished or not, without asking a model.

        The bilingual edition adds ``-bi`` to the file name; ``files`` has the final name.
        """
        out_format, out_path = _output(destination)
        return _result(
            self._start(bilingual).run_assemble(
                fspath(source), out_format=out_format, out_path=out_path
            )
        )

    def _start(self, bilingual: bool = False) -> Orchestrator:
        """Give every call its own configuration: a run freezes languages and prompts in it."""
        config = self._config.model_copy(deep=True)
        config.output = OutputConfig(mono=not bilingual, bilingual=bilingual, about_page=False)
        return Orchestrator(
            config,
            client=self._llm,
            allow_glossary_notes=True,
            customization=self._customization,
        )


def _private_runner(config: Config, storage: Storage) -> Orchestrator:
    """Bind the same pipeline to an isolated project rather than the official files."""
    return Orchestrator(config, storage=storage, allow_glossary_notes=True)


def _output(destination: str | PathLike[str]) -> tuple[str, str]:
    path = fspath(destination)
    extension = os.path.splitext(path)[1].lower()
    if extension not in _FORMATS:
        raise ValueError(
            f"Cannot write {extension or 'a file without extension'}: use {', '.join(_FORMATS)}"
        )
    return _FORMATS[extension], path


def _result(done: dict[str, Any]) -> BookResult:
    return BookResult(
        tuple(Path(path) for path in done.get("outputs", ())),
        tuple(done.get("review_issues") or ()),
    )

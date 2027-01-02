"""Translate important text three times and merge the best of each attempt."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..concurrency import parallel
from ..config import Config
from ..i18n.genres import DEFAULT_GENRE
from ..llm.base import LLMClient
from ..llm.connection import ModelLike
from ..text.markers import mark
from ..text.richtext import RichText
from ..text.ruby import strip_ruby_markers
from ..text.units import Unit, as_rich, as_translation, unit_list
from .agents.precision import (
    PrecisionAgent,
    PrecisionCallRecorder,
    PrecisionError,
    PrecisionInputs,
)
from .agents.prompts import protected_object_guidance
from .base import ModelStep, TermsLike, term_list
from .customization import Readings

__all__ = [
    "PrecisionCallRecorder",
    "PrecisionError",
    "PrecisionInputs",
    "PrecisionTranslator",
]


class PrecisionTranslator(ModelStep):
    """Write three independent drafts, then one translation that learns from all of them.

    This costs four requests where Translator needs one. Use it for passages that matter.
    """

    _agent_types = (PrecisionAgent,)
    _templates = ("precision_generation_system",)
    _settings = {"translation_mode": "three_draft_synthesis"}
    _agents: tuple[PrecisionAgent]
    _workers = 3

    def __init__(
        self,
        model: ModelLike,
        source: str,
        target: str,
        *,
        instructions: str = "",
        system: str | None = None,
        genre: str = DEFAULT_GENRE,
        readings: str | Readings = "hint",
        max_workers: int = 3,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be at least 1")
        super().__init__(
            model,
            source,
            target,
            instructions=instructions,
            system=system,
            genre=genre,
            readings=readings,
        )
        self._workers = min(max_workers, 3)  # There are only three drafts to write at once.

    @classmethod
    def from_config(
        cls, llm: LLMClient, config: Config, *, recorder: PrecisionCallRecorder | None = None
    ) -> PrecisionTranslator:
        step = cls.__new__(cls)
        step._bind(llm, config)
        step._agents = (PrecisionAgent(llm, config, recorder=recorder),)
        return step

    def translate(
        self,
        units: Iterable[Unit | RichText | str],
        *,
        glossary: TermsLike = (),
        context: str = "",
        following: str = "",
        style: str = "",
        synopsis: str = "",
        digest: str = "",
    ) -> list[RichText]:
        """Return one translation per unit, like Translator, in a single group of requests."""
        sources = [
            as_rich(unit.text if isinstance(unit, Unit) else unit) for unit in unit_list(units)
        ]
        if not sources:
            return []
        marked = [mark(source, f"u{index}") for index, source in enumerate(sources)]
        inputs = PrecisionInputs(
            tuple(item.plain for item in marked),
            tuple(term_list(glossary)),
            context,
            style,
            synopsis,
            digest,
            [item.references() for item in marked],
            following,
        )
        drafts = [
            draft
            for _, draft in parallel(
                lambda _: self.draft(inputs), range(3), max_workers=self._workers
            )
        ]
        return [
            replace(source, unresolved=(), readings=False)
            if text == item.plain
            else as_translation(
                item.restore([strip_ruby_markers(text) if source.readings else text]), source
            )
            for source, item, text in zip(
                sources, marked, self.synthesize(inputs, drafts), strict=True
            )
        ]

    def draft(self, inputs: PrecisionInputs) -> list[str]:
        """Write one independent text-level draft."""
        shown = self._show_inputs(inputs)
        return self._originals(inputs, shown, self._agents[0].translate(shown))

    def synthesize(self, inputs: PrecisionInputs, drafts: list[list[str]]) -> list[str]:
        """Merge exactly three drafts into the final text."""
        shown = self._show_inputs(inputs)
        return self._originals(inputs, shown, self._agents[0].synthesize(shown, drafts))

    def _show_inputs(self, inputs: PrecisionInputs) -> PrecisionInputs:
        if self._config.show_reading is None:
            return inputs
        sources, references = self._shown_all(inputs.sources, inputs.annotation_contexts)
        return replace(
            inputs,
            sources=tuple(sources),
            annotation_contexts=references or [],
            next_source=self._shown(inputs.next_source),
        )

    @staticmethod
    def _originals(
        inputs: PrecisionInputs, shown: PrecisionInputs, targets: list[str]
    ) -> list[str]:
        """Symbols are copied from the source: copy what the document says, not what was shown."""
        return [
            source if target == seen and source != seen else target
            for source, seen, target in zip(inputs.sources, shown.sources, targets, strict=True)
        ]

    @property
    def last_call(self) -> str | None:
        """The recorder's reference for this instance's latest call."""
        return self._agents[0].last_call_ref

    @staticmethod
    def validate(inputs: PrecisionInputs, targets: object) -> list[str]:
        """Check saved or external output against the document's structure."""
        return PrecisionAgent._targets(inputs, targets)

    @staticmethod
    def object_guidance(markers: list[str]) -> str:
        """Return the object rules a request with these markers contains."""
        return protected_object_guidance(markers)

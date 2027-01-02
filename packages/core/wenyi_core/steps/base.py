"""Shared construction and prompt customization for every model step."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, ClassVar, TypeVar, cast

from ..config import READING_TEMPLATES, Config, PipelineConfig
from ..errors import UnsupportedLanguageError
from ..i18n.genres import DEFAULT_GENRE
from ..i18n.languages import require_source_language, require_target_language
from ..i18n.policy.overrides import PromptOverride
from ..llm.base import LLMClient
from ..llm.connection import ModelLike, as_client
from ..models.glossary import GlossaryTerm
from ..text.ruby import present_readings
from .agents.base import Agent
from .customization import Prompt, Readings

StepT = TypeVar("StepT", bound="ModelStep")
TermsLike = Iterable[GlossaryTerm] | Mapping[str, str]


class ModelStep:
    """One model task for one language pair. Engine creates and combines these for you.

    ``model`` is a name, a Model or an existing client.

    ``instructions`` extend the built-in guidance. ``system`` replaces it, and the fixed
    output contract is appended so a custom prompt cannot break parsing. Both are literal
    text, not templates. ``genre`` selects the built-in wording: ``literary`` or
    ``academic``. Steps that write or check a translation also accept ``readings``: what to do
    with pronunciation printed above words (see Readings). Instances keep no per-call state and
    may be shared between threads.
    """

    _agent_types: ClassVar[tuple[type[Agent], ...]]
    # Prompt templates that receive ``instructions``; ``system`` replaces the first one.
    _templates: ClassVar[tuple[str, ...]]
    _contract: ClassVar[str] = ""
    # Workflow settings that select which prompts a configuration freezes.
    _settings: ClassVar[Mapping[str, Any]] = {}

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
    ) -> None:
        target = require_target_language(target)
        if require_source_language(source, allow_auto=True) == target:
            raise UnsupportedLanguageError(f"Source and target are both {target}")
        overrides = self.prompt_overrides(Prompt(instructions, system))
        policy = Readings.resolve(readings)
        if policy is not None and not set(self._templates) & set(READING_TEMPLATES):
            raise TypeError(f"{type(self).__name__} always sees marked readings")
        # Notes on glossary terms are read when a term has one; nothing generates them here.
        config = Config(
            source_lang=source,
            target_lang=target,
            pipeline=PipelineConfig(glossary_note_workers=1, **self._settings),
        )
        config.set_prompt_genre(genre)
        config.customize(overrides, policy)
        self._bind(as_client(model), config)
        for agent in self._agents:
            # A caller saves what a step returns. Only an unusable reply may fall back to the
            # previous text; a failed request or damaged text must not look like finished work.
            agent.raise_request_errors = True

    @classmethod
    def prompt_overrides(cls, prompt: Prompt) -> dict[str, PromptOverride]:
        """Translate a Prompt into changes to the templates this step uses."""
        if prompt.system is not None and not cls._contract:
            raise TypeError(f"{cls.__name__} accepts instructions, not a whole system prompt")
        added = (prompt.instructions,) if prompt.instructions.strip() else ()
        if prompt.system is None and not added:
            return {}
        return {
            name: PromptOverride(added, prompt.system if position == 0 else None, cls._contract)
            for position, name in enumerate(cls._templates)
        }

    @classmethod
    def from_config(cls: type[StepT], llm: LLMClient, config: Config) -> StepT:
        """Build the step from a workflow's shared configuration and frozen prompts."""
        step = cls.__new__(cls)
        step._bind(llm, config)
        return step

    def _bind(self, llm: LLMClient, config: Config) -> None:
        self._llm = llm
        self._config = config
        self._agents = tuple(agent_type(llm, config) for agent_type in self._agent_types)

    @property
    def llm(self) -> LLMClient:
        return self._llm

    @property
    def config(self) -> Config:
        return self._config

    @property
    def languages(self) -> tuple[str, str]:
        return self._config.source_lang, self._config.target_lang

    def refresh_languages(self) -> None:
        """Adopt the shared configuration again after a workflow detected its languages."""
        for agent in self._agents:
            agent.src = self._config.source_lang
            agent.tgt = self._config.target_lang
            agent.language_policy = self._config.language_policy(agent.policy_phase)

    def _shown(self, text: str) -> str:
        """Return source text the way the model should see its readings."""
        show = self._config.show_reading
        return text if show is None else present_readings(text, [], show)[0]

    def _shown_all(
        self,
        texts: Iterable[str],
        references: list[list[dict[str, str]]] | None,
        marks: list[bool] | None = None,
    ) -> tuple[list[str], list[list[dict[str, str]]] | None]:
        """Like ``_shown``, for texts whose objects are positioned by character offset.

        ``marks`` tells which texts mark readings at all; by default every text may.
        """
        originals = list(texts)
        show = self._config.show_reading
        if show is None:
            return originals, references
        pairs = [
            present_readings(text, rows, show) if marks is None or marks[index] else (text, rows)
            for index, (text, rows) in enumerate(
                zip(originals, references or [[] for _ in originals], strict=True)
            )
        ]
        return [text for text, _ in pairs], None if references is None else [
            rows for _, rows in pairs
        ]


def term_list(glossary: TermsLike) -> list[GlossaryTerm]:
    """Accept a Glossary, any iterable of terms or a plain ``{source: target}`` mapping."""
    if isinstance(glossary, Mapping):
        mapping = cast(Mapping[str, str], glossary)
        return [GlossaryTerm(source, target) for source, target in mapping.items()]
    return list(cast(Iterable[GlossaryTerm], glossary))

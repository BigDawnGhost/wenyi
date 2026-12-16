"""What a caller may change about the built-in book workflow."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from wenyi_core import ModelStep, Readings, Unit
from wenyi_core.config import Config
from wenyi_core.i18n.policy.overrides import PromptOverride


@dataclass(frozen=True)
class BookCustomization:
    """Changes to the built-in book workflow; everything not named keeps working as it does.

    ``select(unit)`` decides what is translated. It receives the units ``read`` would return,
    whole even where the workflow keeps a long paragraph in parts, so chapters, roles such as
    ``note`` and the text itself are all available. Whatever it rejects is written in its
    source text and takes part in no step: no request, no review, no terms. A translation it
    rejects later is kept, and written again once the paragraph is wanted again.

    ``prompts`` holds the changed prompt templates of each task, as ``Engine.prompt_overrides``
    returns them. ``readings`` is ``hint``, ``ignore``, ``inline`` or a Readings object. With
    ``note_context=False`` the text of a note is no longer shown while translating the sentence
    that refers to it.

    ``steps`` maps a step class to your subclass of it, which the workflow then uses instead.
    Saved reviews and summaries are identified by prompts and model, not by your code: use a
    new folder after changing what such a subclass does.
    """

    select: Callable[[Unit], bool] | None = None
    prompts: Mapping[str, Mapping[str, PromptOverride]] = field(default_factory=dict)
    readings: str | Readings = "hint"
    note_context: bool = True
    steps: Mapping[type[ModelStep], type[ModelStep]] = field(default_factory=dict)

    def apply(self, config: Config) -> None:
        """Put the wording into a configuration, before anything freezes its prompts."""
        overrides: dict[str, PromptOverride] = {}
        for task, changes in self.prompts.items():
            if not _used(config, changes):
                raise ValueError(f"This workflow configuration does not use the prompt {task!r}")
            overrides |= changes
        config.customize(overrides, Readings.resolve(self.readings))

    def step(self, base: type[Any]) -> type[Any]:
        """Return the class to use where the workflow normally uses ``base``."""
        return self.steps.get(base, base)


def _used(config: Config, overrides: Mapping[str, PromptOverride]) -> bool:
    return any(
        name in dict(config.language_policy(phase).templates)
        for phase in ("analysis", "translation", "review")
        for name in overrides
    )

"""Choices that change how a step treats a text."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Prompt:
    """Your wording for one model step.

    ``instructions`` extend the built-in guidance. ``system`` replaces it, for the steps that
    allow it; the fixed output contract is appended so parsing keeps working. Both are literal
    text, not templates.
    """

    instructions: str = ""
    system: str | None = None


@dataclass(frozen=True)
class Readings:
    """How pronunciation printed above words (ruby, furigana) reaches the model.

    ``show(reading)`` returns the text the model sees after the word. ``instructions`` tell
    it what to do with that text. The document itself is never changed.
    """

    show: Callable[[str], str]
    instructions: str

    @staticmethod
    def resolve(value: str | Readings) -> Readings | None:
        """Return the treatment a name stands for; None is the built-in one."""
        if isinstance(value, Readings):
            return value
        if value not in _READINGS:
            raise ValueError(
                f"Unknown readings: {value!r}; use {', '.join(_READINGS)} or a Readings object"
            )
        return _READINGS[value]


# ``hint`` is the built-in treatment: the reading is shown as a marked hint and left out of
# the translation, so it needs no override.
_READINGS: Mapping[str, Readings | None] = {
    "hint": None,
    "ignore": Readings(
        lambda reading: "",
        "Pronunciation printed above words was removed from the source. Do not add any.",
    ),
    "inline": Readings(
        lambda reading: f"（{reading}）",
        "Text in full-width parentheses directly after a word may be a reading or gloss that "
        "was printed above it. Keep a gloss that adds meaning, translated, in parentheses "
        "after the translated word. Omit one that only shows how the word is pronounced.",
    ),
}

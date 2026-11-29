"""Semantic context a request producer can supply before sending messages."""

from typing import Literal

# A variant distinguishes requests that share a model operation. The producer that
# selected the prompt supplies it; neither routing nor preparation inspects wording.
RequestVariant = Literal["merge", "fallback", "continuation", "precision", "range", "recheck"]
RequestTurnKind = Literal["initial", "tool", "repair"]


class RequestPreparationError(ValueError):
    """A request failed before inference, not a transport or response failure."""

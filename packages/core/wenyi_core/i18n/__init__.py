"""Pure language rules and prompt resources without agent, pipeline or state dependencies."""

from .languages import (
    normalize_language,
    normalize_source_language,
    require_language,
    require_source_language,
)

__all__ = [
    "normalize_language",
    "normalize_source_language",
    "require_language",
    "require_source_language",
]

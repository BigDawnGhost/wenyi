"""Apply a caller's own wording to a frozen prompt plan, including its cache identity."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from ..resources import read_text
from .models import PolicyPlan, content_hash


@dataclass(frozen=True)
class PromptOverride:
    """Changes to one prompt template. All text is literal, never a template itself."""

    instructions: tuple[str, ...] = ()
    system: str | None = None
    contract: str = ""  # Shared resource appended to ``system`` so output stays parseable.

    def merged(self, other: PromptOverride) -> PromptOverride:
        return PromptOverride(
            (*self.instructions, *other.instructions),
            self.system if other.system is None else other.system,
            other.contract or self.contract,
        )


def apply_overrides(plan: PolicyPlan, overrides: Mapping[str, PromptOverride]) -> PolicyPlan:
    """Return the plan with changed templates; untouched plans keep their identity."""
    templates = dict(plan.templates)
    changed = {name: override for name, override in overrides.items() if name in templates}
    if not changed:
        return plan
    for name, override in changed.items():
        if override.system is not None:
            contract = read_text(f"shared/{override.contract}.txt")
            templates[name] = _literal(f"{override.system.strip()}\n\n{contract}")
        for text in override.instructions:
            templates[name] = (
                f"{templates[name].rstrip()}\n\nAdditional instructions:\n{_literal(text.strip())}\n"
            )
    changes = {name: templates[name] for name in sorted(changed)}
    return replace(
        plan,
        templates=tuple(templates.items()),
        fingerprint=content_hash([plan.fingerprint, changes]),
        semantic_fingerprint=content_hash([plan.semantic_fingerprint, changes]),
    )


def _literal(text: str) -> str:
    """Escape user text inside a prompt template, so ``$5`` means five dollars."""
    return text.replace("$", "$$")

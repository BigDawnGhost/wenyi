"""Render task templates and language rules with language-independent JSON keys."""

from __future__ import annotations

import re
from functools import lru_cache
from string import Template

from .genres import DEFAULT_GENRE, Genre, compose
from .policy.models import PolicyContext, PolicyPlan
from .policy.resolver import resolve_policy
from .resources import read_text

PROMPT_OPERATIONS = ("prompt.language_rules",)


@lru_cache(maxsize=None)
def template(name: str, *, genre: Genre = DEFAULT_GENRE) -> Template:
    if not re.fullmatch(r"[a-z_]+", name):
        raise ValueError(f"Invalid prompt name: {name}")
    return Template(compose(read_text(f"tasks/{name}.txt"), genre=genre))


def render(
    name: str, *, src: str = "en", tgt: str = "en", plan: PolicyPlan | None = None, **kwargs
) -> str:
    """Render a task prompt; only an explicit locale selects ja/zh-specific guidance."""
    if plan is None:
        plan = resolve_policy(PolicyContext(src, tgt))
    elif not plan.matches_direction(src, tgt):
        raise ValueError("Prompt language policy does not match the requested direction")
    for key, value in plan.rules_for(name).items():
        kwargs.setdefault(key, value)
    kwargs.setdefault("source_context", "")
    frozen_templates = dict(plan.templates)
    selected = (
        Template(frozen_templates[name])
        if name in frozen_templates
        else template(name, genre=plan.context.genre)
    )
    # Substitute once: literal $ and braces in content stay intact; missing arguments fail.
    try:
        return selected.substitute(**kwargs)
    except KeyError as error:
        raise ValueError(f"Prompt {name} is missing argument: {error.args[0]}") from error

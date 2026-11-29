"""Explicit, invocation-local language customization for SDK prompts and editions."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field, fields, replace
from types import MappingProxyType
from typing import Literal

from ..i18n.languages import normalize_language, require_language
from ..i18n.policy.models import PolicyContext, PolicyPlan
from ..i18n.policy.tasks import TASKS
from ._language_plan import compile_language_plan

__all__ = [
    "DirectionPolicy",
    "ExportLanguage",
    "LanguagePack",
    "LanguagePolicy",
    "LanguageVariant",
    "PolicyContext",
    "PolicyOverride",
    "PolicyPlan",
    "PromptPhase",
    "resolve_language_policy",
]

PromptPhase = Literal["analysis", "translation", "review"]
_BODY_SYSTEM_TASKS = ("translator_system", "polisher_system")
_PHASES = ("analysis", "translation", "review")


def _task_family(task: str) -> str:
    return "polisher" if task == "polisher_continue_user" else task.rsplit("_", 1)[0]


_TASK_FAMILIES = frozenset(map(_task_family, TASKS))


def _validate_tag(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*", value
    ):
        raise ValueError(f"Expected a language tag, got {value!r}")


@dataclass(frozen=True)
class LanguagePolicy:
    """Trusted fragments for an SDK language pack or a standalone body step.

    ``None`` inherits the task's built-in behavior; ``""`` removes the editable fragment.
    Prompt-specific fields apply where the template consumes them. ``guidance`` and ``style``
    add instructions to a task without replacing its shared evidence or output contract.
    """

    source_guidance: str | None = None
    target_guidance: str | None = None
    pair_guidance: str | None = None
    punctuation: str | None = None
    title_rule: str | None = None
    term_guidance: str | None = None
    digest_length: str | None = None
    synopsis_length: str | None = None
    guidance: str | None = None
    style: str | None = None

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            if value is not None and not isinstance(value, str):
                raise TypeError(f"LanguagePolicy.{item.name} must be a string or None")

    def overlay(self, later: LanguagePolicy | None) -> LanguagePolicy:
        """Merge explicit fields, including empty strings, from a higher-priority layer."""
        if later is None:
            return self
        return replace(
            self,
            **{
                item.name: value
                for item in fields(later)
                if (value := getattr(later, item.name)) is not None
            },
        )


PolicyOverride = LanguagePolicy | Callable[[PolicyContext], LanguagePolicy]


@dataclass(frozen=True, kw_only=True)
class ExportLanguage:
    """Writer options, independently inherited from the packaged export defaults.

    The target tag is used by EPUB/HTML, the about locale by EPUB, and the font by
    native DOCX. An empty font disables the packaged font override.
    """

    language_tag: str | None = None
    about_locale: Literal["en", "zh"] | None = None
    docx_target_font: str | None = None

    def __post_init__(self) -> None:
        if self.language_tag is not None:
            _validate_tag(self.language_tag)
        if self.about_locale is not None and self.about_locale not in ("en", "zh"):
            raise ValueError("Only the en and zh EPUB about-page locales are packaged")
        font = self.docx_target_font
        if font is not None and (not isinstance(font, str) or (font and not font.strip())):
            raise ValueError("docx_target_font must be a font name or an empty string")


@dataclass(frozen=True)
class LanguageVariant:
    """An SDK-only direction identity with an explicit label and packaged execution base."""

    code: str
    _: KW_ONLY
    base: str
    label: str
    inherit_rules: bool = False

    def __post_init__(self) -> None:
        _validate_tag(self.code)
        if self.code.lower() == "auto" or normalize_language(self.code):
            raise ValueError(f"Language variant cannot replace a packaged identity: {self.code!r}")
        object.__setattr__(self, "base", require_language(self.base))
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("Language variant requires a nonblank prompt label")
        if not isinstance(self.inherit_rules, bool):
            raise TypeError("Language variant inherit_rules must be a boolean")


def _checked_policy(policy: object) -> LanguagePolicy:
    if not isinstance(policy, LanguagePolicy):
        raise TypeError("policy must supply a LanguagePolicy")
    return policy


@dataclass(frozen=True, kw_only=True)
class DirectionPolicy:
    """Overrides for one exact source/target direction.

    Precedence is defaults, phase, task family, exact template, then the body step's
    local ``policy=``. ``None`` inherits; empty strings explicitly clear fragments.
    General guidance and style go to system prompts unless an exact template is named.
    """

    defaults: LanguagePolicy | None = None
    phases: Mapping[PromptPhase, LanguagePolicy] = field(default_factory=dict)
    tasks: Mapping[str, LanguagePolicy] = field(default_factory=dict)
    export: ExportLanguage | None = None

    def __post_init__(self) -> None:
        if self.defaults is not None:
            _checked_policy(self.defaults)
        for phase, rules in self.phases.items():
            if phase not in _PHASES:
                raise ValueError(f"Unknown language pack prompt phase: {phase!r}")
            _checked_policy(rules)
        for task, rules in self.tasks.items():
            if task not in TASKS and task not in _TASK_FAMILIES:
                raise ValueError(f"Unknown language pack prompt task: {task!r}")
            _checked_policy(rules)
        if self.export is not None and not isinstance(self.export, ExportLanguage):
            raise TypeError("export must be an ExportLanguage")
        object.__setattr__(self, "phases", MappingProxyType(dict(self.phases)))
        object.__setattr__(self, "tasks", MappingProxyType(dict(self.tasks)))

    def _rules(self, phase: PromptPhase, task: str) -> LanguagePolicy:
        rules = (self.defaults or LanguagePolicy()).overlay(self.phases.get(phase))
        rules = rules.overlay(self.tasks.get(_task_family(task)))
        if not task.endswith("_system"):
            rules = replace(rules, guidance=None, style=None)
        return rules.overlay(self.tasks.get(task))


@dataclass(frozen=True)
class LanguagePack:
    """A named, invocation-local catalog of trusted language overrides.

    Variant tags may be referenced only via the selected pack. ``inherit_rules=True``
    reuses the base's language-specific conventions and capabilities for a compatible
    variant. Without it, the prompts use the explicit label and shared guidance only;
    the base still selects packaged execution behavior and does not certify support.
    """

    name: str
    _: KW_ONLY
    directions: Mapping[tuple[str, str], DirectionPolicy] = field(default_factory=dict)
    variants: Sequence[LanguageVariant] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Language pack requires a nonblank name")
        seen: set[str] = set()
        variants = tuple(self.variants)
        for variant in variants:
            if not isinstance(variant, LanguageVariant):
                raise TypeError("variants must contain LanguageVariant objects")
            key = variant.code.lower()
            if key in seen:
                raise ValueError(f"Duplicate language variant: {variant.code!r}")
            seen.add(key)
        object.__setattr__(self, "variants", variants)
        directions = {}
        for pair, rules in self.directions.items():
            if not isinstance(pair, tuple) or len(pair) != 2:
                raise ValueError("Direction keys must be (source, target) tuples")
            if not isinstance(rules, DirectionPolicy):
                raise TypeError("directions must contain DirectionPolicy values")
            direction = (self._language(pair[0], allow_auto=True)[0], self._language(pair[1])[0])
            if direction in directions:
                raise ValueError(f"Duplicate language pack direction: {direction!r}")
            directions[direction] = rules
        object.__setattr__(self, "directions", MappingProxyType(directions))

    def _language(
        self, code: str, *, allow_auto: bool = False
    ) -> tuple[str, LanguageVariant | None]:
        if isinstance(code, str):
            normalized = code.strip().lower().replace("_", "-")
            for variant in self.variants:
                if normalized == variant.code.lower():
                    return variant.code, variant
        return require_language(code, allow_auto=allow_auto), None

    def resolve(
        self, context: PolicyContext, *, policy: PolicyOverride | None = None
    ) -> PolicyPlan:
        """Freeze the selected phase for a built-in or pack-local language direction."""
        source, source_variant = self._language(context.source, allow_auto=True)
        target, target_variant = self._language(context.target)
        return _freeze(
            replace(context, source=source, target=target),
            self.directions.get((source, target)),
            policy,
            source_variant,
            target_variant,
        )


def _freeze(
    context: PolicyContext,
    direction: DirectionPolicy | None,
    policy: PolicyOverride | None,
    source_variant: LanguageVariant | None,
    target_variant: LanguageVariant | None,
) -> PolicyPlan:
    local = (
        _checked_policy(policy(context) if callable(policy) else policy)
        if policy is not None
        else None
    )
    return compile_language_plan(
        context,
        rules_by_task=_prompt_overrides(context, direction, local),
        source_variant=source_variant,
        target_variant=target_variant,
        export_language=direction.export if direction else None,
    )


def _prompt_overrides(
    context: PolicyContext, direction: DirectionPolicy | None, local: LanguagePolicy | None
) -> dict[str, LanguagePolicy]:
    if context.phase == "export":
        return {}
    if direction and (direction.defaults or direction.phases or direction.tasks):
        policies = {task: direction._rules(context.phase, task) for task in TASKS}
    elif local and context.phase == "translation":
        # Without pack rules, standalone body policies only use language fragments and notes.
        body = replace(
            local, title_rule=None, term_guidance=None, digest_length=None, synopsis_length=None
        )
        return dict.fromkeys(_BODY_SYSTEM_TASKS, body)
    else:
        return {}
    if local and context.phase == "translation":
        for task in _BODY_SYSTEM_TASKS:
            policies[task] = policies[task].overlay(local)
    return policies


def resolve_language_policy(
    context: PolicyContext,
    *,
    language_pack: LanguagePack | None = None,
    source: str | None = None,
    target: str | None = None,
    policy: PolicyOverride | None = None,
) -> PolicyPlan:
    """Bind SDK choices to the execution bases in an existing configuration or snapshot.

    Use ``LanguagePack.resolve`` to preview a direction directly, without a base context.
    With an existing context, an explicit source/target may select its corresponding
    variant, but cannot silently replace the configured execution base.
    """
    if language_pack is not None and not isinstance(language_pack, LanguagePack):
        raise TypeError("language_pack must be a LanguagePack")
    base_source = require_language(context.source, allow_auto=True)
    base_target = require_language(context.target)
    actual_source, actual_target = (
        base_source if source is None else source,
        base_target if target is None else target,
    )
    if language_pack is not None:
        src, src_variant = language_pack._language(actual_source, allow_auto=True)
        tgt, tgt_variant = language_pack._language(actual_target)
    else:
        src = require_language(actual_source, allow_auto=True)
        tgt = require_language(actual_target)
        src_variant = tgt_variant = None
    if (src_variant.base if src_variant else src, tgt_variant.base if tgt_variant else tgt) != (
        base_source,
        base_target,
    ):
        raise ValueError("SDK language selection does not match the configured execution bases")
    return _freeze(
        replace(context, source=src, target=tgt),
        language_pack.directions.get((src, tgt)) if language_pack is not None else None,
        policy,
        src_variant,
        tgt_variant,
    )

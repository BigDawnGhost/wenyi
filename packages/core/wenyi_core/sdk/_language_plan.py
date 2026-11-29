"""Compile SDK overlays on the packaged policy and prompt contracts."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ..i18n.languages import honorific_rule
from ..i18n.policy.models import (
    CONFIGURED_GUIDANCE_TASKS,
    ExportOptions,
    PolicyContext,
    PolicyPlan,
    ResolvedOperation,
    content_hash,
    used_rule_keys,
)
from ..i18n.policy.resolver import (
    _compile_policy,
    _Guidance,
    _language_profiles,
    _policy_identity,
    _prompt_guidance,
    _resources,
    _validate_context,
    resolve_policy,
)

if TYPE_CHECKING:
    from .languages import ExportLanguage, LanguagePolicy, LanguageVariant


@dataclass(frozen=True)
class _ComposedPlan(PolicyPlan):
    source_base: str | None = None
    target_base: str | None = None

    @property
    def source_profile(self) -> str:
        return self.source_base or self.context.source

    @property
    def target_profile(self) -> str:
        return self.target_base or self.context.target

    @property
    def export_source_tag(self) -> str | None:
        return self.context.source if self.source_base is not None else None

    def matches_direction(self, source: str, target: str) -> bool:
        def base(requested: str, actual: str, profile: str) -> str:
            if requested and requested.strip().lower().replace("_", "-") == actual.lower():
                return profile
            return requested

        return super().matches_direction(
            base(source, self.context.source, self.source_profile),
            base(target, self.context.target, self.target_profile),
        )

    def rules_for(self, task: str) -> dict[str, str]:
        values = super().rules_for(task)
        slots = _rule_slots(task, values)
        return {
            **{key: value for key, value in values.items() if not key.startswith("sdk:")},
            **{slot: values[key] for slot, key in slots.items()},
        }

    def _task_rule_values(
        self, prefix: str, templates: tuple[tuple[str, str], ...]
    ) -> dict[str, str]:
        rules = dict(self.prompt_values)
        if any(_rule_slots(task, rules) for task, _ in templates):
            return _consumed_rules(templates, rules)
        return super()._task_rule_values(prefix, templates)

    @property
    def _bases(self) -> dict[str, str]:
        return {
            key: value
            for key, value in (("source_base", self.source_base), ("target_base", self.target_base))
            if value is not None
        }

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        del data["source_base"], data["target_base"]
        return {**data, **self._bases}

    def preview(self) -> dict[str, Any]:
        return {**super().preview(), **self._bases}

    def task_fingerprint(self, prefix: str) -> str:
        fingerprint = super().task_fingerprint(prefix)
        return content_hash((fingerprint, self._bases)) if self._bases else fingerprint


def _rule_slots(task: str, rules: Mapping[str, str]) -> dict[str, str]:
    prefix = f"sdk:{task}:"
    return {key.removeprefix(prefix): key for key in rules if key.startswith(prefix)}


def _consumed_rules(
    templates: tuple[tuple[str, str], ...], rules: Mapping[str, str]
) -> dict[str, str]:
    """Hash what each selected template actually consumes, not the rules it replaced."""
    effective = {}
    for task, text in templates:
        slots = _rule_slots(task, rules)
        if task in CONFIGURED_GUIDANCE_TASKS:
            slots.setdefault("lang_guidance", "configured_lang_guidance")
        for variable in used_rule_keys(((task, text),)):
            key = slots.get(variable, variable)
            if key in rules:
                effective[key] = rules[key]
    return effective


def _join(*fragments: str) -> str:
    return "\n".join(dict.fromkeys(fragment for fragment in fragments if fragment))


def _prompt_overlays(
    plan: PolicyPlan, by_task: Mapping[str, LanguagePolicy], guidance: _Guidance
) -> tuple[tuple[tuple[str, str], ...], dict[str, str]]:
    templates = []
    overlays = {}
    for task, text in plan.templates:
        if (policy := by_task.get(task)) is not None:
            replacements = {
                "punct_rule": policy.punctuation,
                "title_rule": policy.title_rule,
                "digest_length": policy.digest_length,
                "synopsis_length": policy.synopsis_length,
            }
            if policy.term_guidance is not None:
                replacements["term_guidance"] = _join(policy.term_guidance, guidance.evidence)
            language_fragments = {
                name: value
                for name, value in (
                    ("source", policy.source_guidance),
                    ("target", policy.target_guidance),
                    ("pair", policy.pair_guidance),
                )
                if value is not None
            }
            if language_fragments:
                selected = replace(guidance, **language_fragments)
                replacements["lang_guidance"] = _join(*selected.direction_fragments())
                replacements["target_guidance"] = _join(
                    policy.source_guidance or "",
                    *selected.target_fragments(),
                    policy.pair_guidance or "",
                )
            notes = _join(policy.guidance or "", policy.style or "")
            if notes:
                text += "\n\n${sdk_notes}"
                replacements["sdk_notes"] = notes
            slots = used_rule_keys(((task, text),))
            baseline = plan.rules_for(task)
            overlays.update(
                (f"sdk:{task}:{slot}", value)
                for slot, value in replacements.items()
                if slot in slots and value is not None and value != baseline.get(slot)
            )
        templates.append((task, text))
    return tuple(templates), overlays


def _export_overlay(
    plan: PolicyPlan, style: ExportLanguage | None, target_variant: LanguageVariant | None
) -> tuple[ExportOptions, tuple[ResolvedOperation, ...]]:
    export, selections = plan.export, plan.selections
    if target_variant is not None:
        # The base executes the export, but does not label it.
        export = replace(export, language_tag=target_variant.code)
    context = plan.context
    if context.phase != "export" or style is None:
        return export, selections
    if context.format in {"epub", "html"} and style.language_tag is not None:
        export = replace(export, language_tag=style.language_tag)
    if context.format == "epub" and context.about_page and style.about_locale is not None:
        export = replace(export, about_locale=style.about_locale)
    if context.format == "docx" and style.docx_target_font is not None:
        if context.backend != "native":
            raise ValueError("docx_target_font requires the native DOCX writer")
        export = replace(export, target_font=style.docx_target_font or None)
        # The explicit font replaces the packaged font rather than stacking with it.
        selections = tuple(op for op in selections if op.id != "docx.chinese_font")
    return export, selections


def compile_language_plan(
    context: PolicyContext,
    *,
    rules_by_task: Mapping[str, LanguagePolicy],
    source_variant: LanguageVariant | None,
    target_variant: LanguageVariant | None,
    export_language: ExportLanguage | None,
) -> PolicyPlan:
    source_base = source_variant.base if source_variant else None
    target_base = target_variant.base if target_variant else None
    has_variant = source_base is not None or target_base is not None
    guidance: _Guidance | None = None
    if not has_variant:
        plan = resolve_policy(context)
    else:
        base = _validate_context(
            replace(
                context, source=source_base or context.source, target=target_base or context.target
            )
        )
        source, target = _language_profiles(base)
        if source_variant is not None:
            source = {
                **(source if source_variant.inherit_rules else {}),
                "label": source_variant.label,
            }
        if target_variant is not None:
            if not target_variant.inherit_rules:
                target = {
                    "target_guidance": "Use natural prose in the requested target language.",
                    "punctuation_rule": "Use the target language's punctuation conventions.",
                    "title_rule": "Use the target language's conventions for titles and section labels.",
                    "digest_length": "150 words",
                    "synopsis_length": "350 words",
                }
            target = {**target, "label": target_variant.label, "english_name": target_variant.label}
        if base.phase != "export":
            # Exact pair rules do not carry over to a different direction identity.
            guidance = _prompt_guidance(base, source, target, honorific_rule("auto", base.target))
        plan = _compile_policy(base, source, target, pair=None, guidance=guidance)

    templates, overlays = plan.templates, {}
    if rules_by_task and templates:
        if guidance is None:
            guidance = _prompt_guidance(plan.context, *_language_profiles(plan.context))
        templates, overlays = _prompt_overlays(plan, rules_by_task, guidance)
    export, selections = _export_overlay(plan, export_language, target_variant)
    if not (has_variant or overlays or export != plan.export or selections != plan.selections):
        return plan
    if overlays:
        selections = tuple(
            replace(op, origins=(*op.origins, "sdk")) if op.id == "prompt.language_rules" else op
            for op in selections
        )

    actual = replace(plan.context, source=context.source, target=context.target)
    values = dict(plan.prompt_values) | overlays
    resources = _resources(actual, templates, export)
    identity = _policy_identity(
        actual,
        selections,
        _consumed_rules(templates, values),
        resources,
        export,
    )
    if source_base is not None:
        identity["source_base"] = source_base
    if target_base is not None:
        identity["target_base"] = target_base
    return _ComposedPlan(
        actual,
        selections,
        tuple(sorted(values.items())),
        templates,
        resources,
        export,
        content_hash(identity),
        content_hash({key: value for key, value in identity.items() if key != "source_identity"}),
        source_base,
        target_base,
    )

"""Immutable policy contracts without workflow, model-client or storage dependencies."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..genres import DEFAULT_GENRE, Genre
from ..languages import require_language

CONFIGURED_GUIDANCE_TASKS = frozenset(
    {"translator_system", "review_fixer_system", "precision_generation_system"}
)


def used_rule_keys(templates: Iterable[tuple[str, str]]) -> set[str]:
    """Return the rule keys referenced by ``${key}``/``$key`` placeholders in templates.

    Single source of truth for :meth:`PolicyPlan.task_fingerprint` and
    ``resolver.resolve_policy``; the two previously kept divergent copies (audit X-4).
    """
    return set(re.findall(r"\$\{?(\w+)", "\n".join(text for _, text in templates)))


Point = Literal[
    "prompt.compose",
    "candidate.validate",
    "export.style",
    "export.metadata",
]
Role = Literal["source", "target", "pair"]
Phase = Literal["analysis", "translation", "review", "export"]


def content_hash(value: Any) -> str:
    """Hash effective JSON content, independently of dictionary insertion order."""
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class OperationBinding(BaseModel):
    """Strict developer/profile binding; options are validated against the registry."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    mode: Literal["auto", "on", "off"] = "auto"
    options: dict[str, Any] = Field(default_factory=dict)


class ExportDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    language_tag: str | None = Field(default=None, min_length=1)
    about_locale: Literal["en", "zh"] | None = None

    @field_validator("language_tag", "about_locale", mode="before")
    @classmethod
    def reject_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Export policy defaults cannot be null")
        if isinstance(value, str) and not value.strip():
            # Align with registry.validate_options: blank strings are not valid values
            # (audit Y-4/D-2).
            raise ValueError("Export policy defaults cannot be blank")
        return value


class ProfilePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source: dict[str, OperationBinding] = Field(default_factory=dict)
    target: dict[str, OperationBinding] = Field(default_factory=dict)
    export: ExportDefaults = Field(default_factory=ExportDefaults)


class PairPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    operations: dict[str, OperationBinding] = Field(default_factory=dict)
    export: ExportDefaults = Field(default_factory=ExportDefaults)


@dataclass(frozen=True)
class OperationSpec:
    id: str
    point: Point
    implementation_version: str = "1"
    contract_version: int = 1
    roles: tuple[Role, ...] = ("source", "target", "pair")
    languages: tuple[str, ...] = ()
    paths: tuple[str, ...] = ("book",)
    formats: tuple[str, ...] = ()
    backends: tuple[str, ...] = ()
    options_schema: tuple[tuple[str, str, str], ...] = ()
    requires: tuple[str, ...] = ()
    after: tuple[str, ...] = ()
    before: tuple[str, ...] = ()
    exclusive_group: str = ""
    writes: tuple[str, ...] = ()
    failure_policy: Literal["stop", "report"] = "stop"
    llm_operations: tuple[str, ...] = ()


@dataclass(frozen=True)
class PolicyContext:
    source: str
    target: str
    phase: Phase = "translation"
    path: Literal["book"] = "book"
    format: str = ""
    backend: str = "native"
    source_identity: str = ""
    task_groups: tuple[str, ...] = ()
    bilingual: bool = False
    order: Literal["target_first", "source_first"] = "target_first"
    preserve_source_style: bool = False
    about_page: bool = True
    genre: Genre = DEFAULT_GENRE


@dataclass(frozen=True)
class ResolvedOperation:
    id: str
    point: Point
    implementation_version: str
    contract_version: int
    options: tuple[tuple[str, str], ...]
    origins: tuple[str, ...]
    enabled: bool
    reason: str
    llm_operations: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExportOptions:
    language_tag: str
    about_locale: str = "en"
    target_font: str | None = None


@dataclass(frozen=True)
class PolicyPlan:
    context: PolicyContext
    selections: tuple[ResolvedOperation, ...]
    prompt_values: tuple[tuple[str, str], ...]
    templates: tuple[tuple[str, str], ...]
    resources: tuple[tuple[str, str], ...]
    export: ExportOptions
    fingerprint: str
    semantic_fingerprint: str

    @property
    def source_profile(self) -> str:
        return self.context.source

    @property
    def target_profile(self) -> str:
        return self.context.target

    @property
    def export_source_tag(self) -> str | None:
        """Optional source metadata tag; otherwise a writer can keep the manifest's tag."""
        return None

    def matches_direction(self, source: str, target: str) -> bool:
        return self.source_profile == require_language(
            source, allow_auto=True
        ) and self.target_profile == require_language(target)

    @property
    def operations(self) -> tuple[ResolvedOperation, ...]:
        return tuple(op for op in self.selections if op.enabled)

    def enabled(self, operation: str) -> bool:
        return any(op.id == operation and op.enabled for op in self.selections)

    def rules_for(self, task: str) -> dict[str, str]:
        """Return a detached view of the rule slots as consumed by this task."""
        values = dict(self.prompt_values)
        if task in CONFIGURED_GUIDANCE_TASKS:
            values["lang_guidance"] = values.pop("configured_lang_guidance")
        return values

    def selection(self, operation: str) -> ResolvedOperation:
        return next(op for op in self.selections if op.id == operation)

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": 1, **asdict(self)}

    def preview(self) -> dict[str, Any]:
        """Expose decisions and identity without embedding complete prompt templates."""
        return {
            "fingerprint": self.fingerprint,
            "context": asdict(self.context),
            "semantic_fingerprint": self.semantic_fingerprint,
            "selections": [asdict(op) for op in self.selections],
            "resources": dict(self.resources),
            "export": asdict(self.export),
            "model_operations": sorted(
                {model for op in self.operations for model in op.llm_operations}
            ),
            "may_require_model_calls": self.context.phase != "export",
        }

    def _task_rule_values(
        self, prefix: str, templates: tuple[tuple[str, str], ...]
    ) -> dict[str, str]:
        used = used_rule_keys(templates)
        values = {key: value for key, value in self.prompt_values if key in used}
        if prefix in {"translator", "review_fixer", "precision"} and "lang_guidance" in used:
            values["lang_guidance"] = dict(self.prompt_values)["configured_lang_guidance"]
        return values

    def task_fingerprint(self, prefix: str) -> str:
        """Bind a derived artifact to an exact template or a task family's templates."""
        templates = tuple(
            (name, text)
            for name, text in self.templates
            if name == prefix or name.startswith(prefix + "_")
        )
        return content_hash(
            {
                "source": self.context.source,
                "target": self.context.target,
                "source_identity": self.context.source_identity,
                "path": self.context.path,
                "templates": templates,
                "rules": self._task_rule_values(prefix, templates),
                "operations": [
                    (op.id, op.implementation_version, op.contract_version, op.options)
                    for op in self.operations
                    if op.point == "prompt.compose"
                ],
            }
        )

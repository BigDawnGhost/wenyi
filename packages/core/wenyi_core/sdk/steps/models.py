"""Optional implementations of text steps using Wenyi's routed model client."""

from __future__ import annotations

from typing import Literal

from ...agents.polisher import Polisher
from ...agents.translator import Translator
from ...config import Config
from ...llm.base import LLMClient, Messages
from ...llm.factory import build_client
from ...models.glossary import GlossaryTerm
from ..languages import (
    LanguagePack,
    LanguagePolicy,
    PolicyContext,
    PolicyOverride,
    PolicyPlan,
    resolve_language_policy,
)
from ..prompts import PromptStage, has_prompt_replacements
from ..terms import GlossaryInput, term_snapshot
from . import Passage
from ._model_step import (
    ModelTextStep,
    PreparedTextStep,
    PromptBuilder,
    PromptInput,
    _Execute,
    _messages,
)

__all__ = [
    "LanguagePolicy",
    "ModelTextStep",
    "PolicyContext",
    "PreparedTextStep",
    "PromptBuilder",
    "PromptInput",
    "translate_step",
    "polish_step",
]


def _bind_model(
    task: Literal["translator", "polisher"],
    config: Config,
    client: LLMClient | None,
    glossary_terms: GlossaryInput,
    policy: PolicyOverride | None,
    language_pack: LanguagePack | None,
    source: str | None,
    target: str | None,
) -> tuple[Config, LLMClient, list[GlossaryTerm], PolicyPlan]:
    """Keep the language, glossary and routing inputs from the same configuration."""
    if config.source_lang == "auto":
        raise ValueError("Set an explicit source language; standalone steps do not run detection")
    bound = config.model_copy(deep=True)
    groups = (
        (task, "glossary_note")
        if task == "translator" and bound.pipeline.glossary_note_workers
        else (task,)
    )
    context = PolicyContext(
        bound.source_lang, bound.target_lang, task_groups=groups, genre=bound.prompt_genre
    )
    plan = resolve_language_policy(
        context, language_pack=language_pack, source=source, target=target, policy=policy
    )
    model = client if client is not None else build_client(bound)
    stages = (
        {PromptStage.TRANSLATION_BODY, PromptStage.TRANSLATION_FALLBACK}
        if task == "translator"
        else {PromptStage.POLISH_BODY}
    )
    if has_prompt_replacements(model, stages):
        raise ValueError("Use the text step's prompt= argument to preserve exact preview messages")
    return bound, model, list(term_snapshot(glossary_terms)), plan


def translate_step(
    config: Config,
    *,
    client: LLMClient | None = None,
    glossary_terms: GlossaryInput = (),
    style: str = "",
    context: str = "",
    book_synopsis: str = "",
    chapter_digest: str = "",
    next_source: str = "",
    policy: PolicyOverride | None = None,
    prompt: PromptBuilder | None = None,
    language_pack: LanguagePack | None = None,
    source: str | None = None,
    target: str | None = None,
) -> ModelTextStep:
    """Make a standard body translation step. Existing candidates, including '', are kept."""
    bound, model, terms, plan = _bind_model(
        "translator", config, client, glossary_terms, policy, language_pack, source, target
    )

    def prepare(batch: tuple[Passage, ...]) -> tuple[Messages, _Execute]:
        targets = {p.id: p.source if p.target is None else p.target for p in batch}
        pending = [p for p in batch if p.target is None]
        sources = [p.source for p in pending]
        indices, following = Translator.batch_positions(sources, next_source)
        if not indices:
            return [], lambda *_: targets
        rows = tuple(pending[i] for i in indices)
        agent = Translator(model, bound, language_policy=plan)

        def default_messages() -> Messages:
            return agent.batch_messages(
                [p.source for p in rows],
                glossary_terms=terms,
                style=style,
                context=context,
                book_synopsis=book_synopsis,
                chapter_digest=chapter_digest,
                next_source=following,
                include_note_lookup=prompt is None,
            )

        messages = _messages(
            prompt,
            default_messages,
            operation="translation.body",
            passages=rows,
            policy=plan,
            glossary_terms=terms,
            style=style,
            context=context,
            book_synopsis=book_synopsis,
            chapter_digest=chapter_digest,
            next_source=following,
        )

        def execute(first_request: Messages, edited: bool) -> dict[str, str]:
            if edited or prompt is not None:
                # A replacement owns its whole request. Do not recover with an official prompt.
                output = agent.translate_messages(first_request, n=len(rows))
                return targets | dict(zip((p.id for p in rows), output, strict=True))
            output = agent.translate_batch(
                sources,
                glossary_terms=terms,
                style=style,
                context=context,
                book_synopsis=book_synopsis,
                chapter_digest=chapter_digest,
                next_source=next_source,
                initial_messages=first_request,
            )
            return targets | dict(zip((p.id for p in pending), output, strict=True))

        return messages, execute

    return ModelTextStep(prepare)


def polish_step(
    config: Config,
    *,
    client: LLMClient | None = None,
    glossary_terms: GlossaryInput = (),
    style: str = "",
    policy: PolicyOverride | None = None,
    prompt: PromptBuilder | None = None,
    language_pack: LanguagePack | None = None,
    source: str | None = None,
    target: str | None = None,
) -> ModelTextStep:
    """Make a fresh, source-aware polishing step for supplied drafts, including external ones."""
    bound, model, terms, plan = _bind_model(
        "polisher", config, client, glossary_terms, policy, language_pack, source, target
    )

    def prepare(batch: tuple[Passage, ...]) -> tuple[Messages, _Execute]:
        targets: dict[str, str] = {}
        for p in batch:
            if p.target is None:
                raise ValueError(f"Polishing requires a draft for passage {p.id!r}")
            targets[p.id] = p.target
        rows = tuple(p for p in batch if targets[p.id].strip())
        if not rows:
            return [], lambda *_: targets
        agent = Polisher(model, bound, language_policy=plan)

        def default_messages() -> Messages:
            return agent.pair_messages(
                [p.source for p in rows],
                [targets[p.id] for p in rows],
                glossary_terms=terms,
                style=style,
            )

        messages = _messages(
            prompt,
            default_messages,
            operation="polish.body",
            passages=rows,
            policy=plan,
            glossary_terms=terms,
            style=style,
        )

        def execute(first_request: Messages, edited: bool) -> dict[str, str]:
            output = agent.polish_messages(first_request, n=len(rows))
            return targets | dict(zip((p.id for p in rows), output, strict=True))

        return messages, execute

    return ModelTextStep(prepare)

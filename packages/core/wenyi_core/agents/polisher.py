"""Polishing agent using the body polishing route.
Improve literary quality in the target language without changing information or paragraph
count. Prefer appending a polish user turn to the translation conversation so shared
prompt prefixes stay cacheable. Preserve the original translation on alignment failure so
polishing cannot drop paragraphs.
"""

from __future__ import annotations

from ..models.glossary import GlossaryTerm
from . import prompts
from .base import Agent, Messages


class Polisher(Agent):
    def polish(
        self,
        targets: list[str],
        *,
        glossary_terms: list[GlossaryTerm] | None = None,
        style: str = "",
        next_source: str = "",
        sources: list[str] | None = None,
    ) -> list[str]:
        """Polish an aligned list in a fresh conversation; return input unchanged on failure."""
        if not targets:
            return []
        system, user = self._fresh_prompt(
            targets, prompts.numbered(targets), sources or [], glossary_terms, style, next_source
        )
        items = self._ask_json(
            system, user, operation="polish.body", key="polished", default=None, item_type=str
        )
        if isinstance(items, list) and len(items) == len(targets):
            return items
        return list(targets)

    def polish_pairs(
        self,
        sources: list[str],
        targets: list[str],
        *,
        glossary_terms: list[GlossaryTerm] | None = None,
        style: str = "",
    ) -> list[str]:
        """Polish supplied source/draft pairs without a transcript or silent fallback."""
        messages = self.pair_messages(sources, targets, glossary_terms=glossary_terms, style=style)
        return self.polish_messages(messages, n=len(targets))

    def pair_messages(
        self,
        sources: list[str],
        targets: list[str],
        *,
        glossary_terms: list[GlossaryTerm] | None = None,
        style: str = "",
    ) -> Messages:
        """Prepare a fresh source-aware polishing conversation without calling the model."""
        if len(sources) != len(targets):
            raise ValueError("Polishing requires a draft for each source paragraph")
        if not targets:
            return []
        system, user = self._fresh_prompt(
            targets, prompts.numbered_pairs(sources, targets), sources, glossary_terms, style, ""
        )
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def polish_messages(self, messages: Messages, *, n: int) -> list[str]:
        """Send prepared messages and require one nonblank result per draft."""
        if n < 0:
            raise ValueError("Polishing requires a nonnegative draft count")
        if n == 0:
            return []
        items = self._ask_json_messages(
            messages, operation="polish.body", key="polished", item_type=str
        )
        if (
            not isinstance(items, list)
            or len(items) != n
            or any(not item.strip() for item in items)
        ):
            raise ValueError("Polishing must return one nonblank string per input draft")
        return items

    def _fresh_prompt(
        self,
        targets: list[str],
        numbered_draft: str,
        sources: list[str],
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        next_source: str,
    ) -> tuple[str, str]:
        n = len(targets)
        system = self.render(
            "polisher_system", src=self.src, tgt=self.tgt, n=n
        ) + prompts.protected_object_guidance(targets)
        user = self.render(
            "polisher_user",
            src=self.src,
            tgt=self.tgt,
            glossary=prompts.render_glossary(
                glossary_terms or [],
                source_lang=self.src,
                genre=self.language_policy.context.genre,
                note_source="\n".join(sources) if self.config.pipeline.use_glossary_notes else None,
            ),
            style=style or "(none)",
            n=n,
            numbered_target=numbered_draft,
            next_source=prompts.render_source_reference(next_source),
        )
        return system, user

    def polish_continue(
        self,
        turn: Messages,
        *,
        n: int,
        next_source: str = "",
    ) -> list[str] | None:
        """Append a polish user turn to a successful translation transcript.

        Returns the polished list on success, or ``None`` when the continuation fails so the
        caller can fall back to a standalone polish call or keep the raw translations.
        """
        if n <= 0 or not turn or turn[-1]["role"] != "assistant":
            return None
        continue_user = self.render(
            "polisher_continue_user",
            src=self.src,
            tgt=self.tgt,
            n=n,
            next_source=prompts.render_source_reference(next_source),
        ) + prompts.protected_object_guidance([message["content"] for message in turn])
        messages: Messages = [
            *turn,
            {"role": "user", "content": continue_user},
        ]
        items = self._ask_json_messages(
            messages,
            operation="polish.body",
            key="polished",
            default=None,
            item_type=str,
            variant="continuation",
        )
        if isinstance(items, list) and len(items) == n:
            return items
        return None

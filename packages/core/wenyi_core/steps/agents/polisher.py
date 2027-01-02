"""Polishing agent using the body polishing route.
Improve literary quality in the target language without changing information or paragraph
count. Prefer appending a polish user turn to the translation conversation so shared
prompt prefixes stay cacheable. Preserve the original translation on alignment failure so
polishing cannot drop paragraphs.
"""

from __future__ import annotations

import logging

from ...glossary import rendering
from ...models.glossary import GlossaryTerm
from . import prompts
from .base import Agent, Messages, is_damaged

_LOGGER = logging.getLogger(__name__)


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
        """Polish an aligned list in a fresh conversation; return input unchanged on failure.

        A paragraph that arrives with damaged characters keeps its translation as well.
        """
        if not targets:
            return []
        n = len(targets)
        system = self.render("polisher_system", src=self.src, tgt=self.tgt, n=n)
        user = self.render(
            "polisher_user",
            src=self.src,
            tgt=self.tgt,
            glossary=rendering.render_glossary(
                glossary_terms or [],
                source_lang=self.src,
                genre=self.language_policy.context.genre,
                note_source=(
                    "\n".join(sources or []) if self.config.pipeline.use_glossary_notes else None
                ),
            ),
            object_guidance=prompts.optional_section(prompts.protected_object_rules(targets)),
            style=style or "(none)",
            n=n,
            numbered_target=prompts.numbered(targets),
            next_source=prompts.render_source_reference(next_source),
        )
        items = self._ask_json(
            system,
            user,
            operation="polish.body",
            key="polished",
            default=None,
            item_type=str,
        )
        if not isinstance(items, list) or len(items) != n:
            return list(targets)
        damaged = [is_damaged(new, old) for new, old in zip(items, targets, strict=True)]
        if any(damaged):
            _LOGGER.warning(
                "Kept %d translations whose polished version has damaged characters", sum(damaged)
            )
        return [old if bad else new for new, old, bad in zip(items, targets, damaged, strict=True)]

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
        if n <= 0 or len(turn) < 3:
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
        )
        if not isinstance(items, list) or len(items) != n:
            return None
        shown = [message["content"] for message in turn]
        return None if any(is_damaged(item, *shown) for item in items) else items

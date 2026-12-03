"""Improve finished translations without changing their meaning or paragraph structure."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence

from ..text.markers import mark
from ..text.richtext import Placeholder, RichText
from ..text.ruby import strip_ruby_markers
from ..text.units import Unit, as_translation, unit_list
from .agents.polisher import Polisher as PolisherAgent
from .base import ModelStep, TermsLike, term_list
from .translator import Draft

_LOGGER = logging.getLogger(__name__)


class Polisher(ModelStep):
    """Edit translated prose. A failed or misaligned reply keeps the translation as it was."""

    _agent_types = (PolisherAgent,)
    _templates = ("polisher_system", "polisher_continue_user")
    _contract = "polish_contract"
    _agents: tuple[PolisherAgent]

    def polish(
        self,
        units: Iterable[Unit],
        *,
        glossary: TermsLike = (),
        style: str = "",
        following: str = "",
    ) -> list[RichText]:
        """Return one polished translation per unit; every unit needs a ``target``.

        Objects keep their place; an edit that loses one is not used. Styles lose theirs,
        because the wording changes, and are returned as ``unresolved`` for the Aligner.
        """
        pairs = []
        for unit in unit_list(units):
            if unit.target is None:
                raise ValueError(f"Nothing to polish: {str(unit.text)[:40]!r} has no translation")
            pairs.append((unit, unit.target))
        marked = [mark(target, f"u{index}") for index, (_, target) in enumerate(pairs)]
        editable = [index for index, item in enumerate(marked) if item.plain.strip()]
        edited = self._agents[0].polish(
            [marked[index].text for index in editable],
            glossary_terms=term_list(glossary),
            style=style,
            next_source=self._shown(following),
            sources=[str(pairs[index][0].text) for index in editable],
        )
        results = [target for _, target in pairs]
        for index, text in zip(editable, edited, strict=True):
            if text != marked[index].text and text.strip():
                unit, _ = pairs[index]
                polished = marked[index].restore([text], ())
                if any(isinstance(i, Placeholder) and not i.note for i in polished.unresolved):
                    _LOGGER.warning("Kept a translation whose polished version lost an object")
                    continue
                results[index] = as_translation(polished, unit.text)
        return results

    def refine(
        self,
        draft: Draft,
        sources: Sequence[str],
        *,
        glossary: TermsLike = (),
        style: str = "",
        following: str = "",
    ) -> list[str]:
        """Polish a text-level draft, continuing its conversation when it has one.

        Continuing reuses the provider's prompt cache. If that reply is unusable, or a custom
        ``system`` has to lead the conversation, polish in a fresh one instead; if that fails
        too, the draft is returned unchanged.
        """
        [agent] = self._agents
        following = self._shown(following)
        if draft.conversation is not None and not self._config.replaces_prompt("polisher_system"):
            edited = agent.polish_continue(
                draft.conversation, n=len(draft.indices), next_source=following
            )
            if edited is not None and len(edited) == len(draft.indices):
                targets = list(draft.targets)
                for index, text in zip(draft.indices, edited, strict=True):
                    targets[index] = strip_ruby_markers(text)
                return targets
        polished = agent.polish(
            list(draft.targets),
            glossary_terms=term_list(glossary),
            style=style,
            next_source=following,
            sources=list(sources),
        )
        return polished if len(polished) == len(draft.targets) else list(draft.targets)

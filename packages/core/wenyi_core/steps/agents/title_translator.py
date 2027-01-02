"""Translate aligned title batches without accessing book state."""

import logging

from ...errors import WenyiError
from . import prompts
from .base import Agent, is_damaged
from .translator import AlignmentError

_LOGGER = logging.getLogger(__name__)


class TitleOutputError(WenyiError, RuntimeError):
    """Expose response counts so the caller can retain its rejection event contract."""

    def __init__(self, expected: int, actual: int | None):
        self.expected = expected
        self.actual = actual
        super().__init__(
            "Chapter/TOC title translation returned an invalid number of items: "
            f"expected {expected}, got {actual if actual is not None else 'non-list'}"
        )


class TitleTranslator(Agent):
    """Own title prompts, the existing operation route and response alignment."""

    def translate(self, titles: list[str], glossary_text: str) -> list[str]:
        """Return stripped titles; empty-string fallback belongs to the title plan.

        Titles that arrive with damaged characters are asked for again, without the others.
        """
        out = self._request(titles, glossary_text)
        for attempts in range(self.config.pipeline.align_retry_limit + 1, -1, -1):
            damaged = [i for i, title in enumerate(out) if is_damaged(title, titles[i])]
            if not damaged:
                break
            if not attempts:
                message = (
                    f"{len(damaged)} titles arrived with damaged characters (U+FFFD) every time"
                )
                if self.raise_request_errors:
                    raise AlignmentError(message)
                _LOGGER.warning("%s; keeping them", message)
                break
            try:
                again = self._request([titles[index] for index in damaged], glossary_text)
            except TitleOutputError:
                continue
            for index, title in zip(damaged, again, strict=True):
                out[index] = title
        return out

    def _request(self, titles: list[str], glossary_text: str) -> list[str]:
        system = self.render("title_translator_system", src=self.src, tgt=self.tgt, n=len(titles))
        user = self.render(
            "title_translator_user",
            src=self.src,
            tgt=self.tgt,
            glossary=glossary_text,
            n=len(titles),
            numbered_titles=prompts.numbered(titles),
        )
        data = self.client.complete_json(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            operation="translation.title",
        )
        out = data.get("titles") if isinstance(data, dict) else data
        if not isinstance(out, list) or len(out) != len(titles):
            raise TitleOutputError(len(titles), len(out) if isinstance(out, list) else None)
        return [str(title).strip() for title in out]

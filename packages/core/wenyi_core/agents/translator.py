"""Translation agent using the body translation route.
Guarantee paragraph alignment: N source paragraphs must produce N corresponding
translations. Request an equal-length JSON array, retry count mismatches up to
align_retry_limit, then translate paragraphs individually. This final fallback prevents
entire paragraphs from being omitted.
"""

from __future__ import annotations

import json

from ..agent_tools import BoundTools
from ..alignment.objects import marked_sources
from ..config import Config
from ..i18n.policy.models import PolicyPlan
from ..llm.base import LLMClient
from ..llm.json_parser import JsonParseError
from ..llm.prompt_stages import RequestPreparationError, RequestVariant
from ..llm.retrying import TruncatedResponseError
from ..models.glossary import GlossaryTerm
from . import prompts
from .base import Agent, Messages
from .note_tools import batch_note_tools


class AlignmentError(Exception):
    pass


class Translator(Agent):
    """Body translator.

    After a successful aligned batch call, ``last_batch_turn`` holds the
    conversation so polishing can append another user turn instead of opening a
    new conversation. Per-paragraph fallback clears that transcript.
    """

    def __init__(
        self, client: LLMClient, config: Config, *, language_policy: PolicyPlan | None = None
    ) -> None:
        super().__init__(client, config, language_policy=language_policy)
        self.last_batch_turn: Messages | None = None
        self.last_batch_indices: list[int] | None = None

    @staticmethod
    def needs_translation(source: str) -> bool:
        """Send only nonempty paragraphs containing language characters to the model.
        PDF tables often yield separate hyphens, numbers or placeholders. Models may return
        them empty and trigger alignment errors; preserve those paragraphs unchanged.
        str.isalpha covers Unicode letters including Latin, Chinese, Japanese and Korean.
        """
        stripped = source.strip()
        return bool(stripped) and any(character.isalpha() for character in stripped)

    _needs_translation = needs_translation

    @classmethod
    def batch_positions(cls, sources: list[str], next_source: str = "") -> tuple[list[int], str]:
        """Select model-bound positions and their immediately following source reference."""
        indices = [index for index, source in enumerate(sources) if cls.needs_translation(source)]
        if indices:
            following_index = indices[-1] + 1
            if following_index < len(sources):
                # A filtered trailing number or symbol remains the immediate source neighbor.
                return indices, sources[following_index]
        return indices, next_source

    @staticmethod
    def _validate_annotation_contexts(
        sources: list[str],
        annotation_contexts: list[list[dict[str, str]]] | None,
    ) -> list[list[dict[str, str]]]:
        """Validate paragraph annotation references and retain only stable fields used by the
        prompt.
        """
        if annotation_contexts is None:
            return [[] for _ in sources]
        if not isinstance(annotation_contexts, list) or len(annotation_contexts) != len(sources):
            actual = (
                len(annotation_contexts) if isinstance(annotation_contexts, list) else "not a list"
            )
            raise ValueError(
                f"Annotation context count mismatch: expected {len(sources)} groups, got {actual}"
            )

        normalized: list[list[dict[str, str]]] = []
        for segment_index, items in enumerate(annotation_contexts):
            if not isinstance(items, list):
                raise ValueError(f"Annotation context for paragraph {segment_index} must be a list")
            segment_items: list[dict[str, str]] = []
            for item_index, item in enumerate(items):
                if not isinstance(item, dict):
                    raise ValueError(
                        f"Annotation {item_index} in paragraph {segment_index} must be an object"
                    )
                target_key = item.get("target_key")
                source = item.get("source")
                if not isinstance(target_key, str) or not target_key.strip():
                    raise ValueError(
                        f"Annotation {item_index} in paragraph {segment_index} has no valid target_key"
                    )
                if not isinstance(source, str):
                    raise ValueError(
                        f"Annotation {item_index} in paragraph {segment_index} has no string source"
                    )
                reference = {"target_key": target_key, "source": source}
                if "marker" in item:
                    if not isinstance(item["marker"], str) or not isinstance(
                        item.get("source_offset"), str
                    ):
                        raise ValueError(
                            "Protected object context requires a marker and source offset"
                        )
                    reference.update(marker=item["marker"], source_offset=item["source_offset"])
                segment_items.append(reference)
            normalized.append(segment_items)
        return normalized

    def batch_messages(
        self,
        sources: list[str],
        *,
        glossary_terms: list[GlossaryTerm],
        style: str = "",
        context: str = "",
        next_source: str = "",
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        include_note_lookup: bool = True,
    ) -> Messages:
        """Render a fresh request for already filtered sources, without sending it.

        Set ``include_note_lookup=False`` for a one-shot request: inline glossary guidance
        remains available, but the prompt does not offer to fetch more note evidence.
        """
        messages, _ = self._batch_request(
            sources,
            glossary_terms,
            style,
            context,
            book_synopsis,
            chapter_digest,
            self._validate_annotation_contexts(sources, annotation_contexts),
            next_source,
            include_note_lookup=include_note_lookup,
        )
        return messages

    def _batch_request(
        self,
        sources: list[str],
        glossary_terms: list[GlossaryTerm],
        style: str,
        context: str,
        book_synopsis: str,
        chapter_digest: str,
        annotation_contexts: list[list[dict[str, str]]],
        next_source: str,
        *,
        include_note_lookup: bool = True,
        initial_messages: Messages | None = None,
    ) -> tuple[Messages, BoundTools | None]:
        note_source = "\n".join(sources) if self.config.pipeline.use_glossary_notes else None
        tools = (
            batch_note_tools(glossary_terms, note_source)
            if include_note_lookup and note_source is not None
            else None
        )
        if initial_messages is not None:
            # Replaying the first request still binds note reads to the current batch evidence.
            return initial_messages, tools

        n = len(sources)
        model_sources = marked_sources(sources, annotation_contexts)
        system = self.render(
            "translator_system",
            src=self.src,
            tgt=self.tgt,
        ) + prompts.protected_object_guidance(model_sources)
        user = self.render(
            "translator_user",
            src=self.src,
            tgt=self.tgt,
            style=style or "(none)",
            book_synopsis=book_synopsis or "(none)",
            glossary=prompts.render_glossary(
                glossary_terms,
                source_lang=self.src,
                genre=self.language_policy.context.genre,
                note_source=note_source,
            ),
            annotation_contexts=prompts.render_annotation_contexts(annotation_contexts),
            chapter_digest=chapter_digest or "(none)",
            context=context or "(none)",
            n=n,
            n_minus_1=n - 1,
            numbered_source=prompts.numbered(model_sources),
            next_source=prompts.render_source_reference(next_source),
        )
        if tools is not None:
            user += "\n" + self.render("glossary_note_lookup")
        messages: Messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        return messages, tools

    def _call_batch(
        self,
        sources: list[str],
        glossary_terms: list[GlossaryTerm],
        style: str,
        context: str,
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        next_source: str = "",
        *,
        allow_empty_translations: bool = False,
        initial_messages: Messages | None = None,
        fallback: bool = False,
        attempt: int = 0,
    ) -> tuple[list[str], Messages]:
        """Translate one aligned batch, retaining the transcript for optional polishing.

        When ``allow_empty_translations`` is true (MinerU PDF path), blank strings are kept as
        formal targets so VLM OCR junk that the model refuses to translate does not abort the run.
        """
        messages, tools = self._batch_request(
            sources,
            glossary_terms,
            style,
            context,
            book_synopsis,
            chapter_digest,
            annotation_contexts or [[] for _ in sources],
            next_source,
            initial_messages=initial_messages,
        )
        return self._run_batch_request(
            messages,
            n=len(sources),
            tools=tools,
            allow_empty_translations=allow_empty_translations,
            fallback=fallback,
            attempt=attempt,
        )

    def translate_messages(self, messages: Messages, *, n: int) -> list[str]:
        """Send one caller-owned JSON request with no note turn or alignment recovery."""
        if n < 0:
            raise ValueError("Translation requires a nonnegative paragraph count")
        if n == 0:
            return []
        translations, _ = self._run_batch_request(messages, n=n)
        return translations

    def _run_batch_request(
        self,
        messages: Messages,
        *,
        n: int,
        tools: BoundTools | None = None,
        allow_empty_translations: bool = False,
        fallback: bool = False,
        attempt: int = 0,
    ) -> tuple[list[str], Messages]:
        variant: RequestVariant | None = "fallback" if fallback else None
        messages = self.client.prepare_messages(
            [dict(message) for message in messages],
            operation="translation.body",
            json_mode=True,
            variant=variant,
            turn=attempt,
            turn_kind="repair" if attempt else "initial",
        )
        # Transient provider errors are retried only by the transport. Only JSON protocol errors in
        # successful responses enter alignment recovery, avoiding duplicate retries for 401/403/5xx errors.
        try:
            data, raw = self._complete_json_turn(messages, operation="translation.body")
            if tools is not None and isinstance(data, dict) and set(data) == {"read_note"}:
                try:
                    page = tools.call("read_note", data["read_note"])
                except ValueError as error:
                    raise AlignmentError("Invalid read_note request") from error
                messages = [
                    *messages,
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": json.dumps({"note_evidence": page}, ensure_ascii=False)
                        + "\nNow return only the requested translations.",
                    },
                ]
                messages = self.client.prepare_messages(
                    messages,
                    operation="translation.body",
                    json_mode=True,
                    variant=variant,
                    turn=attempt + 1,
                    turn_kind="tool",
                )
                data, raw = self._complete_json_turn(messages, operation="translation.body")
        except TruncatedResponseError as error:
            raise AlignmentError(
                "The translation response reached the output token limit"
            ) from error
        except JsonParseError as error:
            raise AlignmentError(
                "Cannot parse the translation JSON returned by the model"
            ) from error
        items = data.get("translations") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise AlignmentError("The model did not return a translation array")
        if len(items) != n:
            raise AlignmentError(
                f"Translation count mismatch: expected {n} paragraphs, got {len(items)}"
            )
        if any(not isinstance(item, str) for item in items):
            raise AlignmentError("The model returned a non-string translation")
        if not allow_empty_translations and any(not item.strip() for item in items):
            raise AlignmentError("The model returned an empty or non-string translation")
        turn = [
            *messages,
            {"role": "assistant", "content": raw},
        ]
        return items, turn

    def _translate_one(
        self,
        source,
        glossary_terms,
        style,
        context,
        book_synopsis,
        chapter_digest,
        annotation_context,
        next_source: str,
        *,
        allow_empty_translations: bool = False,
    ) -> str:
        """Use the batch protocol for one paragraph as the final alignment fallback."""
        out, _turn = self._call_batch(
            [source],
            glossary_terms,
            style,
            context,
            book_synopsis,
            chapter_digest,
            [annotation_context],
            next_source=next_source,
            allow_empty_translations=allow_empty_translations,
            fallback=True,
        )
        return out[0]

    def translate_batch(
        self,
        sources: list[str],
        *,
        glossary_terms: list[GlossaryTerm] | None = None,
        style: str = "",
        context: str = "",
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        next_source: str = "",
        allow_empty_translations: bool = False,
        initial_messages: Messages | None = None,
    ) -> list[str]:
        """Translate aligned paragraphs, optionally replaying the official first request.

        ``initial_messages`` replaces only the first model request for the filtered batch.
        Note evidence, alignment retries and per-paragraph fallback still use the batch inputs.
        """
        self.last_batch_turn = None
        self.last_batch_indices = None
        glossary_terms = glossary_terms or []
        n = len(sources)
        annotation_contexts = self._validate_annotation_contexts(sources, annotation_contexts)
        if n == 0:
            return []

        translated_indices, batch_next_source = self.batch_positions(sources, next_source)
        if not translated_indices:
            return list(sources)
        translated_sources = [sources[index] for index in translated_indices]
        translated_annotation_contexts = [
            annotation_contexts[index] for index in translated_indices
        ]

        attempts = self.config.pipeline.align_retry_limit + 1
        for attempt in range(attempts):
            try:
                translated, turn = self._call_batch(
                    translated_sources,
                    glossary_terms,
                    style,
                    context,
                    book_synopsis,
                    chapter_digest,
                    translated_annotation_contexts,
                    next_source=batch_next_source,
                    allow_empty_translations=allow_empty_translations,
                    initial_messages=initial_messages if attempt == 0 else None,
                    attempt=attempt,
                )
                targets = list(sources)
                for index, target in zip(translated_indices, translated):
                    targets[index] = target
                self.last_batch_turn = turn
                self.last_batch_indices = list(translated_indices)
                return targets
            except AlignmentError:
                # Recover only output protocol/alignment errors; the provider handles transport retries.
                continue

        # Fall back to individual paragraphs. If any still fails, stop explicitly and preserve saved
        # batches for resume. Without allow_empty_translations, empty placeholders must not mark
        # the chapter complete; MinerU may persist "" when the model returns a blank string.
        self.last_batch_turn = None
        self.last_batch_indices = None
        targets = list(sources)
        for index, source, annotation_context in zip(
            translated_indices,
            translated_sources,
            translated_annotation_contexts,
        ):
            try:
                targets[index] = self._translate_one(
                    source,
                    glossary_terms,
                    style,
                    context,
                    book_synopsis,
                    chapter_digest,
                    annotation_context,
                    next_source=sources[index + 1] if index + 1 < n else next_source,
                    allow_empty_translations=allow_empty_translations,
                )
            except RequestPreparationError:
                raise
            except Exception as error:
                raise AlignmentError(
                    f"Single-paragraph fallback failed at paragraph {index}"
                ) from error
        return targets

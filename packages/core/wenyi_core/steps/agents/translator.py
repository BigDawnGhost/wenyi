"""Translation agent using the body translation route.
Guarantee paragraph alignment: N source paragraphs must produce N corresponding
translations. Request an equal-length JSON array, retry count mismatches up to
align_retry_limit, then translate paragraphs individually. This final fallback prevents
entire paragraphs from being omitted.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable

from ...glossary import rendering
from ...llm.json_parser import JsonParseError
from ...llm.retrying import TruncatedResponseError
from ...models.glossary import GlossaryTerm
from ...text.alignment.objects import marked_sources
from . import prompts
from .base import Agent, Messages, is_damaged
from .note_tools import batch_note_tools

_LOGGER = logging.getLogger(__name__)


class AlignmentError(Exception):
    pass


class Translator(Agent):
    """Body translator."""

    @staticmethod
    def _needs_translation(source: str) -> bool:
        """Send only nonempty paragraphs containing language characters to the model.
        PDF tables often yield separate hyphens, numbers or placeholders. Models may return
        them empty and trigger alignment errors; preserve those paragraphs unchanged.
        str.isalpha covers Unicode letters including Latin, Chinese, Japanese and Korean.
        """
        stripped = source.strip()
        return bool(stripped) and any(character.isalpha() for character in stripped)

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
    ) -> tuple[list[str], Messages]:
        """Translate one batch and validate output types, count and (by default) nonempty content.

        When ``allow_empty_translations`` is true (MinerU PDF path), blank strings are kept as
        formal targets so VLM OCR junk that the model refuses to translate does not abort the run.
        Returns the translations and the three-turn transcript for optional polish continuation.
        """
        n = len(sources)
        model_sources = marked_sources(sources, annotation_contexts or [[] for _ in sources])
        genre = self.language_policy.context.genre
        # Book- and chapter-level blocks come first and the system prompt never varies, so
        # consecutive batches share a cacheable prefix. Batch-only blocks follow the digest.
        system = self.render("translator_system", src=self.src, tgt=self.tgt)
        notes = (
            rendering.render_term_notes(glossary_terms, "\n".join(sources), genre=genre)
            if self.config.pipeline.use_glossary_notes
            else ""
        )
        user = self.render(
            "translator_user",
            src=self.src,
            tgt=self.tgt,
            style=style or "(none)",
            book_synopsis=book_synopsis or "(none)",
            glossary=rendering.render_glossary(glossary_terms, source_lang=self.src, genre=genre),
            glossary_notes=prompts.optional_section(notes),
            annotation_contexts=prompts.render_annotation_contexts(
                annotation_contexts or [[] for _ in sources]
            ),
            object_guidance=prompts.optional_section(prompts.protected_object_rules(model_sources)),
            chapter_digest=chapter_digest or "(none)",
            context=context or "(none)",
            n=n,
            n_minus_1=n - 1,
            numbered_source=prompts.numbered(model_sources),
            next_source=prompts.render_source_reference(next_source),
        )
        tools = (
            batch_note_tools(glossary_terms, "\n".join(sources))
            if self.config.pipeline.glossary_note_workers
            else None
        )
        if tools is not None:
            user += "\n" + self.render("glossary_note_lookup")
        messages: Messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        # Transient provider errors are retried only by the transport. Only JSON protocol errors in
        # successful responses enter alignment recovery, avoiding duplicate retries for 401/403/5xx errors.
        try:
            data, raw = self._complete_json_turn(messages, operation="translation.body")
            if tools is not None and isinstance(data, dict) and set(data) == {"read_note"}:
                try:
                    page = tools.call("read_note", data["read_note"])
                except ValueError as error:
                    raise AlignmentError("Invalid read_note request") from error
                messages.extend(
                    [
                        {"role": "assistant", "content": raw},
                        {
                            "role": "user",
                            "content": json.dumps({"note_evidence": page}, ensure_ascii=False)
                            + "\nNow return only the requested translations.",
                        },
                    ]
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
    ) -> list[str]:
        """Translate aligned paragraphs and return only their text."""
        return self.draft_batch(
            sources,
            glossary_terms=glossary_terms,
            style=style,
            context=context,
            book_synopsis=book_synopsis,
            chapter_digest=chapter_digest,
            annotation_contexts=annotation_contexts,
            next_source=next_source,
            allow_empty_translations=allow_empty_translations,
        )[0]

    def draft_batch(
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
    ) -> tuple[list[str], Messages | None, list[int]]:
        """Translate aligned paragraphs with one following source segment as reference only.

        Also return the ``system`` / ``user`` / ``assistant`` conversation and the positions it
        translated, so polishing can append a turn instead of starting over. Without one
        request that gave every paragraph, there is no such conversation.
        """
        glossary_terms = glossary_terms or []
        n = len(sources)
        annotation_contexts = self._validate_annotation_contexts(sources, annotation_contexts)
        if n == 0:
            return [], None, []

        translated_indices = [
            index for index, source in enumerate(sources) if self._needs_translation(source)
        ]
        if not translated_indices:
            return list(sources), None, []
        translated_sources = [sources[index] for index in translated_indices]
        translated_annotation_contexts = [
            annotation_contexts[index] for index in translated_indices
        ]
        # A filtered trailing number or symbol remains the immediate source neighbor.
        following_index = translated_indices[-1] + 1
        batch_next_source = sources[following_index] if following_index < n else next_source

        def translate_alone(index: int) -> str:
            return self._translate_one(
                sources[index],
                glossary_terms,
                style,
                context,
                book_synopsis,
                chapter_digest,
                annotation_contexts[index],
                next_source=sources[index + 1] if index + 1 < n else next_source,
                allow_empty_translations=allow_empty_translations,
            )

        attempts = self.config.pipeline.align_retry_limit + 1
        targets = list(sources)
        turn: Messages | None = None
        for _ in range(attempts):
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
                )
            except AlignmentError:
                # Recover only output protocol/alignment errors; the provider handles transport retries.
                continue
            for index, target in zip(translated_indices, translated):
                targets[index] = target
            break
        else:
            # Fall back to individual paragraphs. If any still fails, stop explicitly and preserve saved
            # batches for resume. Without allow_empty_translations, empty placeholders must not mark
            # the chapter complete; MinerU may persist "" when the model returns a blank string.
            for index in translated_indices:
                try:
                    targets[index] = translate_alone(index)
                except Exception as error:
                    if self.raise_request_errors and not isinstance(error, AlignmentError):
                        raise
                    raise AlignmentError(
                        f"Single-paragraph fallback failed at paragraph {index}"
                    ) from error
        if self._mend(sources, targets, translated_indices, translate_alone):
            turn = None
        return targets, turn, translated_indices

    def _mend(
        self,
        sources: list[str],
        targets: list[str],
        indices: list[int],
        translate_alone: Callable[[int], str],
    ) -> bool:
        """Replace damaged targets in place, asking for each paragraph on its own.

        Return whether there were any: the conversation still shows the damaged text.
        """
        damaged = [index for index in indices if is_damaged(targets[index], sources[index])]
        for index in damaged:
            for _ in range(self.config.pipeline.align_retry_limit + 1):
                try:
                    targets[index] = translate_alone(index)
                except AlignmentError:
                    continue
                if not is_damaged(targets[index], sources[index]):
                    break
            else:
                message = f"Paragraph {index} arrived with damaged characters (U+FFFD) every time"
                if self.raise_request_errors:
                    raise AlignmentError(message)
                _LOGGER.warning("%s; keeping it", message)
        return bool(damaged)

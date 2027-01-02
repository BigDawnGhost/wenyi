"""Three independent drafts and one source-aware synthesis with bounded output retries."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from ...errors import WenyiError
from ...glossary import rendering
from ...llm.base import Messages
from ...llm.json_parser import JsonParseError, parse_json_loose
from ...llm.retrying import TruncatedResponseError
from ...models.glossary import GlossaryTerm
from ...text.alignment.objects import marked_sources
from . import prompts
from .base import Agent, is_damaged
from .translator import Translator

_LOGGER = logging.getLogger(__name__)
PrecisionCallRecorder = Callable[
    [str, Messages, Callable[[], str], Callable[[str], list[str]]],
    tuple[list[str], str],
]


class PrecisionError(WenyiError, ValueError):
    """A precision response cannot safely be used for document backfill."""


@dataclass(frozen=True)
class PrecisionInputs:
    sources: tuple[str, ...]
    terms: tuple[GlossaryTerm, ...]
    context: str
    style: str
    book_synopsis: str
    chapter_digest: str
    annotation_contexts: list[list[dict[str, str]]]
    next_source: str
    allow_empty_translations: bool = False


class PrecisionAgent(Agent):
    """Keep a stable source prefix; synthesis receives drafts as data, not prior chat turns."""

    def __init__(self, client, config, *, recorder: PrecisionCallRecorder | None = None):
        super().__init__(client, config)
        self._recorder = recorder
        self.last_call_ref: str | None = None

    def _packet(self, inputs: PrecisionInputs) -> str:
        annotations = Translator._validate_annotation_contexts(
            list(inputs.sources), inputs.annotation_contexts
        )
        return self.render(
            "precision_packet",
            packet=json.dumps(
                {
                    "style": inputs.style,
                    "book_synopsis": inputs.book_synopsis,
                    "glossary": rendering.render_glossary(
                        list(inputs.terms),
                        source_lang=self.src,
                        genre=self.language_policy.context.genre,
                        note_source="\n".join(inputs.sources)
                        if self.config.pipeline.use_glossary_notes
                        else None,
                    ),
                    "chapter_digest": inputs.chapter_digest,
                    "context": inputs.context,
                    "sources": marked_sources(list(inputs.sources), annotations),
                    "annotations": json.loads(prompts.render_annotation_contexts(annotations)),
                    "next_source": inputs.next_source,
                    "allow_empty_translations": inputs.allow_empty_translations,
                },
                ensure_ascii=False,
            ),
        )

    def _call(self, inputs: PrecisionInputs, task: str, payload: dict, operation: str) -> list[str]:
        if not any(Translator._needs_translation(source) for source in inputs.sources):
            return list(inputs.sources)
        object_guidance = prompts.protected_object_guidance(
            [item.get("marker", "") for group in inputs.annotation_contexts for item in group]
        )
        # Object rules follow the batch packet, so batches with and without objects share the
        # system prompt and the packet's book-level prefix.
        messages: Messages = [
            {"role": "system", "content": self.render("precision_generation_system")},
            {"role": "user", "content": self._packet(inputs)},
            {
                "role": "user",
                "content": self.render(
                    f"precision_{task}", task=json.dumps(payload, ensure_ascii=False)
                )
                + object_guidance,
            },
        ]

        retries_remaining = self.config.pipeline.align_retry_limit
        feedback: list[dict[str, str]] = []
        last_raw: dict[str, str] = {}
        while True:
            attempt = messages + feedback

            def invoke(attempt: Messages = attempt) -> str:
                # Match standard translation: leave output limits to the model/provider configuration.
                text = self.client.complete(attempt, operation=operation, json_mode=True)
                last_raw["raw"] = text
                return text

            def validate(raw: str) -> list[str]:
                data = parse_json_loose(raw)
                # Match standard translation: accept both {"translations": [...]} and a bare array.
                items = data.get("translations") if isinstance(data, dict) else data
                targets = self._targets(inputs, items)
                # Not part of ``_targets``, which also reads finished work of earlier versions.
                if any(map(is_damaged, targets, inputs.sources)):
                    message = f"{operation}: the reply has damaged characters (U+FFFD)"
                    if retries_remaining > 0 or self.raise_request_errors:
                        raise PrecisionError(message)
                    _LOGGER.warning("%s every time; keeping it", message)
                return targets

            try:
                if self._recorder:
                    targets, self.last_call_ref = self._recorder(
                        operation, attempt, invoke, validate
                    )
                    return targets
                return validate(invoke())
            except (PrecisionError, JsonParseError, TruncatedResponseError) as error:
                # Output recovery is separate from provider transport retries and archival failures.
                if retries_remaining <= 0:
                    if isinstance(error, PrecisionError):
                        raise
                    raise PrecisionError(
                        f"{operation}: invalid or truncated precision response"
                    ) from error
                retries_remaining -= 1
                if isinstance(error, TruncatedResponseError) or "raw" not in last_raw:
                    # Feedback cannot raise an output cap; without a received reply it is empty.
                    continue
                # Models that merge or drop segments repeat the mistake on identical retries;
                # quote the rejected reply and restate the exact structural contract instead.
                feedback.extend(
                    [
                        {"role": "assistant", "content": last_raw["raw"]},
                        {
                            "role": "user",
                            "content": (
                                f"The previous reply failed local validation: {error}. "
                                'Return only a JSON object like {"translations": ["...", ...]} '
                                f"with exactly {len(inputs.sources)} strings, one per requested "
                                "segment in task.segments order. Do not merge, split, omit or "
                                "pad segments, and do not add extra fields."
                            ),
                        },
                    ]
                )

    @staticmethod
    def _targets(inputs: PrecisionInputs, targets: object) -> list[str]:
        """Validate structure and restore protected sources without splitting."""
        if not isinstance(targets, list):
            raise PrecisionError("Precision output did not include a translations array")
        if len(targets) != len(inputs.sources):
            raise PrecisionError(
                "Precision output count does not match the document segments: "
                f"expected {len(inputs.sources)}, got {len(targets)}"
            )
        output: list[str] = []
        for index, (source, target) in enumerate(zip(inputs.sources, targets)):
            if not isinstance(target, str):
                raise PrecisionError(f"Precision output {index} must be a string")
            if not Translator._needs_translation(source):
                target = source
            elif not inputs.allow_empty_translations and not target.strip():
                raise PrecisionError(f"Precision output {index} must not be blank")
            output.append(target)
        return output

    def translate(self, inputs: PrecisionInputs) -> list[str]:
        return self._call(
            inputs,
            "translate",
            {"segments": list(range(len(inputs.sources)))},
            "translation.body",
        )

    def synthesize(self, inputs: PrecisionInputs, drafts: list[list[str]]) -> list[str]:
        if len(drafts) != 3:
            raise PrecisionError("Precision synthesis requires three initial drafts")
        drafts = [self._targets(inputs, draft) for draft in drafts]
        # Keep all draws in checkpoints; identical text is not additional evidence.
        distinct = [list(draft) for draft in dict.fromkeys(tuple(draft) for draft in drafts)]
        return self._call(
            inputs,
            "synthesize",
            {"segments": list(range(len(inputs.sources))), "drafts": distinct},
            "polish.body",
        )

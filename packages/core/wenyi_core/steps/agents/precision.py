"""Three independent drafts and one source-aware synthesis with bounded output retries."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from ...errors import WenyiError
from ...glossary import rendering
from ...glossary.store import GlossaryStore, source_matches_text
from ...llm.base import Messages
from ...llm.json_parser import JsonParseError, parse_json_loose
from ...llm.retrying import TruncatedResponseError
from ...models.glossary import SOURCE_ONLY_TYPES, GlossaryTerm
from ...text.alignment.objects import marked_sources
from . import prompts
from .base import Agent
from .translator import Translator

PrecisionCallRecorder = Callable[
    [str, Messages, Callable[[], str], Callable[[str], list[str]]],
    tuple[list[str], str],
]

# A misaligned reply keeps the requested count, so only content can expose it. Glossary
# entities carry a fixed target and appear in one or two segments of a batch, which makes
# them a positional probe: a one-segment shift moves every anchor off its own segment.
_MIN_ANCHOR_MATCHES = 4
_MIN_ANCHOR_MARGIN = 3
# Repeating a neighbour's translation is another count-preserving failure. Short replies
# such as "Yes." and "Yeah." may translate identically, so only substantial text counts.
_MIN_REPEAT_CHARS = 12


class PrecisionError(WenyiError, ValueError):
    """A precision response cannot safely be used for document backfill."""


class PrecisionOutputError(PrecisionError):
    """A received reply exists but cannot be mapped onto the batch's segments."""


def _distinctive_anchors(inputs: PrecisionInputs) -> list[tuple[str, tuple[int, ...]]]:
    """Return fixed glossary targets and the segments that must contain them.

    Only terms naming one or two segments of this batch participate: a repeated address
    such as "Mac" cannot tell a shifted reply from an aligned one.
    """
    occurrences: dict[str, list[int]] = {}
    for index, source in enumerate(inputs.sources):
        for term in GlossaryStore.terms_in(list(inputs.terms), source):
            occurrences.setdefault(term.source, []).append(index)
    anchors: list[tuple[str, tuple[int, ...]]] = []
    for term in inputs.terms:
        if term.type in SOURCE_ONLY_TYPES:
            continue
        target = term.target.strip()
        if not target or target == term.source.strip():
            continue
        indices = tuple(occurrences.get(term.source, ()))
        if 1 <= len(indices) <= 2:
            anchors.append((target, indices))
    return anchors


def _segment_shift(inputs: PrecisionInputs, targets: list[str]) -> int:
    """Return a one-segment offset when glossary anchors follow the wrong segment.

    A reply that starts one segment early or late keeps the requested count, so this is
    the only structural evidence available without asking the model to judge itself.
    """
    if len(targets) < 3:
        return 0
    anchors = _distinctive_anchors(inputs)
    if not anchors:
        return 0

    def matches(offset: int) -> int:
        total = 0
        for target, indices in anchors:
            for index in indices:
                slot = index + offset
                if 0 <= slot < len(targets) and source_matches_text(target, targets[slot]):
                    total += 1
        return total

    aligned = matches(0)
    for offset in (-1, 1):
        shifted = matches(offset)
        if shifted >= _MIN_ANCHOR_MATCHES and shifted >= aligned + _MIN_ANCHOR_MARGIN:
            return offset
    return 0


def _repeated_neighbour(inputs: PrecisionInputs, targets: list[str]) -> int:
    """Return the earlier index of a pair that repeats one translation verbatim.

    A reply can also keep the count by copying a neighbouring translation into the segment
    that lost its own text. Distinct sources with identical substantial output are not a
    legitimate coincidence.
    """
    for index in range(len(targets) - 1):
        current, following = targets[index].strip(), targets[index + 1].strip()
        if (
            current
            and current == following
            and len(current) >= _MIN_REPEAT_CHARS
            and inputs.sources[index].strip() != inputs.sources[index + 1].strip()
        ):
            return index
    return -1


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
        messages: Messages = [
            {
                "role": "system",
                "content": self.render("precision_generation_system") + object_guidance,
            },
            {"role": "user", "content": self._packet(inputs)},
            {
                "role": "user",
                "content": self.render(
                    f"precision_{task}", task=json.dumps(payload, ensure_ascii=False)
                ),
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
                offset = _segment_shift(inputs, targets)
                if offset:
                    direction = "early" if offset < 0 else "late"
                    raise PrecisionOutputError(
                        "Precision output is misaligned by one segment: translations sit "
                        f"one segment {direction} relative to their sources"
                    )
                repeated = _repeated_neighbour(inputs, targets)
                if repeated >= 0:
                    raise PrecisionOutputError(
                        f"Precision output {repeated} repeats the next segment's translation"
                    )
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
            raise PrecisionOutputError("Precision output did not include a translations array")
        if len(targets) != len(inputs.sources):
            raise PrecisionOutputError(
                "Precision output count does not match the document segments: "
                f"expected {len(inputs.sources)}, got {len(targets)}"
            )
        output: list[str] = []
        for index, (source, target) in enumerate(zip(inputs.sources, targets)):
            if not isinstance(target, str):
                raise PrecisionOutputError(f"Precision output {index} must be a string")
            if not Translator._needs_translation(source):
                target = source
            elif not inputs.allow_empty_translations and not target.strip():
                raise PrecisionOutputError(f"Precision output {index} must not be blank")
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

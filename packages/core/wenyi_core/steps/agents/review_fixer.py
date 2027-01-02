"""Generate temporary single-paragraph replacement candidates for iterative review."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ...config import Config
from ...errors import WenyiError
from ...glossary import rendering
from ...i18n.genres import Genre
from ...llm.base import LLMClient
from ...llm.json_parser import parse_json_result
from ...models.glossary import GlossaryTerm
from ...review.models import text_hash
from . import prompts
from .base import Agent, is_damaged

_OUTPUT_FIELDS = {
    "segment_ref",
    "before_hash",
    "issue_ids",
    "replacement",
    "complete",
}


class ReviewFixerProtocolError(WenyiError, ValueError):
    """Fixer input or output violates the temporary-patch protocol."""


@dataclass(frozen=True)
class ProvisionalPatch:
    """A complete paragraph replacement for the next review, not yet published to formal text."""

    patch_id: str
    round: int
    segment_ref: str
    chapter: int
    index: int
    before_hash: str
    before: str
    after: str
    issue_ids: tuple[str, ...]
    status: Literal["provisional"] = "provisional"

    def as_dict(self) -> dict[str, Any]:
        """Return a stable representation for per-round review records."""
        return {
            "patch_id": self.patch_id,
            "round": self.round,
            "segment_ref": self.segment_ref,
            "chapter": self.chapter,
            "index": self.index,
            "before_hash": self.before_hash,
            "before": self.before,
            "after": self.after,
            "issue_ids": list(self.issue_ids),
            "status": self.status,
        }


def _dialogue_quote_pairs(text: str) -> int:
    """Count complete double-quote pairs to detect loss of existing dialogue boundaries."""
    return (
        text.count('"') // 2
        + min(text.count("“"), text.count("”"))
        + min(text.count("「"), text.count("」"))
    )


def _patch_id(
    *,
    round_number: int,
    segment_ref: str,
    before_hash: str,
    after: str,
    issue_ids: tuple[str, ...],
) -> str:
    """Derive a reproducible, content-sensitive ID from the complete patch payload."""
    payload = json.dumps(
        {
            "round": round_number,
            "segment_ref": segment_ref,
            "before_hash": before_hash,
            "after": after,
            "issue_ids": issue_ids,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"patch-r{round_number:02d}-{text_hash(payload)[:16]}"


def _nearby_text(pairs: Sequence[tuple[str, str]]) -> str:
    """Render neighboring source/target pairs from a fixed snapshot as read-only context."""
    if not pairs:
        return "(none)"
    rendered: list[str] = []
    for ordinal, pair in enumerate(pairs):
        if (
            not isinstance(pair, tuple)
            or len(pair) != 2
            or not all(isinstance(value, str) for value in pair)
        ):
            raise ReviewFixerProtocolError("invalid_nearby_pair")
        source, target = pair
        rendered.append(f"[Context {ordinal}] Source: {source}\n    Translation: {target}")
    return "\n".join(rendered)


def _glossary_text(
    relevant_glossary: Sequence[GlossaryTerm] | str,
    *,
    source_lang: str,
    genre: Genre,
    note_source: str | None = None,
) -> str:
    """Filter structured terms; legacy text remains caller-owned and is not rewritten."""
    if isinstance(relevant_glossary, str):
        return relevant_glossary.strip() or "(none)"
    return rendering.render_glossary(
        list(relevant_glossary), source_lang=source_lang, note_source=note_source, genre=genre
    )


class ReviewFixer(Agent):
    """Generate strictly validated complete-paragraph patches that cannot publish themselves."""

    policy_phase = "review"

    def __init__(self, client: LLMClient, config: Config, *, operation: str = "review.fix"):
        super().__init__(client, config)
        self.operation = operation

    @staticmethod
    def target_hash(target: str) -> str:
        """Return the current translation hash used by the Fixer protocol."""
        if not isinstance(target, str):
            raise ReviewFixerProtocolError("invalid_current_target")
        return text_hash(target)

    @staticmethod
    def _issues(
        issues: Sequence[Mapping[str, Any]],
        *,
        chapter: int,
        index: int,
    ) -> tuple[tuple[str, ...], list[dict[str, Any]]]:
        """Validate issue ownership and guidance fields and produce a minimal serializable
        payload.
        """
        if not issues:
            raise ReviewFixerProtocolError("issues_required")
        issue_ids: list[str] = []
        payload: list[dict[str, Any]] = []
        for issue in issues:
            if not isinstance(issue, Mapping):
                raise ReviewFixerProtocolError("invalid_issue")
            issue_id = issue.get("issue_id")
            detail = issue.get("detail")
            suggestion = issue.get("suggestion")
            if (
                not isinstance(issue_id, str)
                or not issue_id.strip()
                or not isinstance(detail, str)
                or not detail.strip()
                or not isinstance(suggestion, str)
                or not suggestion.strip()
            ):
                raise ReviewFixerProtocolError("invalid_issue")
            issue_id = issue_id.strip()
            if issue_id in issue_ids:
                raise ReviewFixerProtocolError("duplicate_issue_id")
            if "chapter" in issue and issue.get("chapter") != chapter:
                raise ReviewFixerProtocolError("issue_location_mismatch")
            if "index" in issue and issue.get("index") != index:
                raise ReviewFixerProtocolError("issue_location_mismatch")

            item: dict[str, Any] = {
                "issue_id": issue_id,
                "type": str(issue.get("type") or ""),
                "detail": detail.strip(),
                "suggestion": suggestion.strip(),
            }
            for field in ("consistency", "arbitration", "evidence_refs"):
                if field in issue:
                    item[field] = issue[field]
            issue_ids.append(issue_id)
            payload.append(item)
        return tuple(issue_ids), payload

    def propose(
        self,
        round_number: int,
        segment_ref: str,
        chapter: int,
        index: int,
        source: str,
        current_target: str,
        issues: Sequence[Mapping[str, Any]],
        *,
        style: str = "",
        book_synopsis: str = "",
        chapter_digest: str = "",
        relevant_glossary: Sequence[GlossaryTerm] | str = (),
        nearby_pairs: Sequence[tuple[str, str]] = (),
        trace: Callable[[str, dict[str, Any]], None] | None = None,
        object_contexts: list[list[dict[str, str]]] | None = None,
    ) -> ProvisionalPatch:
        """Generate a temporary single-paragraph replacement; raise on protocol errors.
        nearby_pairs must come from the same immutable shadow snapshot. The model may
        consult that context, but output must remain the complete translation of the single
        source paragraph. No formal text is written.
        """
        if isinstance(round_number, bool) or not isinstance(round_number, int) or round_number < 1:
            raise ReviewFixerProtocolError("invalid_round")
        if not isinstance(segment_ref, str) or not segment_ref.strip():
            raise ReviewFixerProtocolError("invalid_segment_ref")
        segment_ref = segment_ref.strip()
        if isinstance(chapter, bool) or not isinstance(chapter, int) or chapter < 0:
            raise ReviewFixerProtocolError("invalid_chapter")
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ReviewFixerProtocolError("invalid_index")
        if not isinstance(source, str) or not source.strip():
            raise ReviewFixerProtocolError("empty_source")
        if not isinstance(current_target, str) or not current_target.strip():
            raise ReviewFixerProtocolError("empty_current_target")

        issue_ids, issue_payload = self._issues(issues, chapter=chapter, index=index)
        before_hash = self.target_hash(current_target)
        system = self.render(
            "review_fixer_system",
            src=self.src,
            tgt=self.tgt,
        )
        user = self.render(
            "review_fixer_user",
            src=self.src,
            tgt=self.tgt,
            style=style.strip() if isinstance(style, str) and style.strip() else "(none)",
            book_synopsis=(
                book_synopsis.strip()
                if isinstance(book_synopsis, str) and book_synopsis.strip()
                else "(none)"
            ),
            chapter_digest=(
                chapter_digest.strip()
                if isinstance(chapter_digest, str) and chapter_digest.strip()
                else "(none)"
            ),
            glossary=_glossary_text(
                relevant_glossary,
                source_lang=self.src,
                genre=self.language_policy.context.genre,
                note_source=source if self.config.pipeline.use_glossary_notes else None,
            ),
            nearby_pairs=_nearby_text(nearby_pairs),
            issues_json=json.dumps(issue_payload, ensure_ascii=False, indent=2),
            segment_ref=segment_ref,
            before_hash=before_hash,
            issue_ids_json=json.dumps(issue_ids, ensure_ascii=False),
            source=source,
            current_target=current_target,
        )
        user += prompts.readonly_object_context(object_contexts)
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        if trace:
            trace("request", {"messages": [dict(message) for message in messages]})
        try:
            raw = self.client.complete(
                messages,
                operation=self.operation,
                json_mode=True,
            )
        except Exception as error:
            if trace:
                trace(
                    "error",
                    {
                        "error_type": type(error).__name__,
                        "error": str(error),
                    },
                )
            raise
        if trace:
            trace("response", {"raw_response": raw})
        try:
            parsed = parse_json_result(raw)
        except ValueError as error:
            raise ReviewFixerProtocolError("malformed_json") from error
        data = parsed.value
        if trace:
            trace(
                "parsed",
                {
                    "value": data,
                    "json_repaired": parsed.repaired,
                    "json_repair_kind": parsed.repair_kind,
                },
            )
        if not parsed.safe_for_complete_payload:
            raise ReviewFixerProtocolError("unsafe_json_repair")
        if not isinstance(data, dict):
            raise ReviewFixerProtocolError("response_not_object")
        if set(data) != _OUTPUT_FIELDS:
            raise ReviewFixerProtocolError("unexpected_fields")
        if data.get("complete") is not True:
            raise ReviewFixerProtocolError("completion_marker_missing")
        if data.get("segment_ref") != segment_ref:
            raise ReviewFixerProtocolError("segment_ref_mismatch")
        if data.get("before_hash") != before_hash:
            raise ReviewFixerProtocolError("before_hash_mismatch")

        returned_ids = data.get("issue_ids")
        if (
            not isinstance(returned_ids, list)
            or any(not isinstance(issue_id, str) for issue_id in returned_ids)
            or len(returned_ids) != len(set(returned_ids))
        ):
            raise ReviewFixerProtocolError("invalid_issue_ids")
        if set(returned_ids) != set(issue_ids):
            raise ReviewFixerProtocolError("issue_ids_mismatch")

        replacement = data.get("replacement")
        if not isinstance(replacement, str) or not replacement.strip():
            raise ReviewFixerProtocolError("empty_replacement")
        replacement = replacement.strip()
        if is_damaged(replacement, source, current_target):
            raise ReviewFixerProtocolError("damaged_replacement")
        if replacement == current_target.strip():
            raise ReviewFixerProtocolError("unchanged_replacement")
        required_quote_pairs = min(
            _dialogue_quote_pairs(source),
            _dialogue_quote_pairs(current_target),
        )
        if _dialogue_quote_pairs(replacement) < required_quote_pairs:
            raise ReviewFixerProtocolError("dropped_dialogue_quotes")

        return ProvisionalPatch(
            patch_id=_patch_id(
                round_number=round_number,
                segment_ref=segment_ref,
                before_hash=before_hash,
                after=replacement,
                issue_ids=issue_ids,
            ),
            round=round_number,
            segment_ref=segment_ref,
            chapter=chapter,
            index=index,
            before_hash=before_hash,
            before=current_target,
            after=replacement,
            issue_ids=issue_ids,
        )

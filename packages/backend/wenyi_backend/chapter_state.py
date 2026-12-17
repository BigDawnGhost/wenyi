"""Whether a chapter still shows the findings of the latest whole-book review."""

from datetime import datetime, timezone
from typing import Any


def _timestamp(value: Any) -> float:
    if not isinstance(value, str):
        return 0.0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def review_is_current(review: dict[str, Any] | None, meta: dict[str, Any]) -> bool:
    """Review results are immutable, so a later manual edit makes them stale.

    Chapters marked reviewed by hand in earlier versions carry `manual_reviewed_at`;
    that mark still dismisses the findings it covered.
    """
    if not review:
        return False
    reviewed = _timestamp(
        review.get("finished_at") or review.get("interrupted_at") or review.get("started_at")
    )
    changed = max(
        _timestamp(meta.get("review_invalidated_at")), _timestamp(meta.get("manual_reviewed_at"))
    )
    return not (changed and changed >= reviewed)

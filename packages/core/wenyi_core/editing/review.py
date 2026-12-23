"""Frozen Review evidence and independent, reversible editorial dispositions."""

from __future__ import annotations

import re
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass

from ..review.presentation import review_items
from ..storage.protocol import Storage
from ..text.units import Unit
from .snapshot import Book, segment_id


def capture_review(store: Storage, result: dict) -> dict | None:
    rid = result.get("review_id")
    if not isinstance(rid, str) or not re.fullmatch(r"review-[A-Za-z0-9_-]+", rid):
        return None
    prefix = f"reviews/{rid}/"
    index = store.read_artifact(prefix + "autofix/index.json")
    autofix = (
        {"index": index, "records": index.get("records", [])} if isinstance(index, dict) else {}
    )
    alerts = store.read_artifact(prefix + "rounds/final/glossary_alerts.json")
    issues = []
    for row in review_items(store, rid, result, autofix):
        if row["kind"] != "issue":
            continue
        records = row["publications"]
        status = row["status"]
        if records and all(r.get("status") == "dismissed" for r in records):
            status = "dismissed"
        location = row["location"]
        key = segment_id(location["chapter"], location["segment_index"]) if location else None
        before = next((r["before"] for r in records if isinstance(r.get("before"), str)), None)
        issues.append(
            {
                "issue_id": row["id"].removeprefix("issue:"),
                "type": row["type"],
                "status": status,
                "detail": row["detail"],
                "suggestion": row["suggestion"],
                "location": key,
                "reasons": list(dict.fromkeys(r["reason"] for r in records if r.get("reason"))),
                "evidence": row["evidence"],
                "before_autofix": before,
                "snapshot_target": location["current_target"] if location else None,
            }
        )
    return {
        "review_id": rid,
        "status": result.get("status"),
        "termination": result.get("termination"),
        "summary": result.get("summary", {}),
        "autofix": result.get("autofix"),
        "glossary_alerts": alerts if isinstance(alerts, list) else [],
        "issues": issues,
    }


@dataclass(frozen=True)
class Finding:
    issue_id: str
    type: str
    status: str
    detail: str
    suggestion: str
    location: str | None
    reasons: list[str]
    evidence: list[dict]
    before_autofix: str | None
    snapshot_target: str | None
    resolution: dict | None
    current_target: str | None
    unit: Unit | None

    @property
    def unresolved(self) -> bool:
        return self.status in {"failed", "pending"} and (
            self.resolution is None or self.resolution["decision"] == "deferred"
        )

    @property
    def changed_since_snapshot(self) -> bool | None:
        return self.current_target != self.snapshot_target if self.unit else None


@dataclass(frozen=True)
class ReviewSnapshot:
    id: str
    summary: dict
    issues: tuple[Finding, ...]

    @property
    def unresolved(self) -> tuple[Finding, ...]:
        return tuple(item for item in self.issues if item.unresolved)


def review_view(book: Book, units: dict[str, Unit]) -> ReviewSnapshot | None:
    if not book.review:
        return None
    review = deepcopy(book.review)
    rid = review["review_id"]
    targets = {segment_id(ci, s.index): s.target for ci, s in book.segments()}
    findings = []
    for item in review.pop("issues"):
        resolution = book.decisions.get(f"review:{rid}:{item['issue_id']}")
        key = item["location"]
        findings.append(
            Finding(
                **item,
                resolution=deepcopy(resolution),
                current_target=targets.get(key),
                unit=units.get(key),
            )
        )
    pending = [r for r in findings if r.unresolved]
    review.update(
        by_status=dict(Counter(r.status for r in findings)),
        unresolved_issues=len(pending),
        unresolved_locations=len({r.location for r in pending if r.unit is not None}),
        unlocated=sum(r.unit is None for r in pending),
    )
    return ReviewSnapshot(rid, review, tuple(findings))

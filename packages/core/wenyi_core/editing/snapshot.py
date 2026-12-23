"""Frozen book content, object references and stable edit locations."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field, replace
from typing import Iterator

from ..errors import ArtifactCorrupt
from ..models.document import Chapter, Segment
from ..models.glossary import GlossaryTerm
from ..storage.protocol import ArtifactStorage, Storage


def digest(value: object) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def save_object(store: ArtifactStorage, value: dict) -> str:
    ref = digest(value)
    key = f"workspace-objects/v1/{ref}.json"
    existing = store.read_artifact(key)
    if existing is None:
        store.write_artifact(key, value)
    elif existing != value:
        raise ArtifactCorrupt("Workspace object digest mismatch")
    return ref


def load_object(store: ArtifactStorage, ref: str) -> dict:
    if not re.fullmatch("[a-f0-9]{64}", ref):
        raise ArtifactCorrupt("Invalid workspace object reference")
    value = store.read_artifact(f"workspace-objects/v1/{ref}.json")
    if not isinstance(value, dict) or digest(value) != ref:
        raise ArtifactCorrupt("Missing or corrupt workspace object")
    return value


def segment_id(ci: int, si: int) -> str:
    return f"segment:{ci}:{si}"


@dataclass
class Book:
    """One materialized revision. The backing objects are never edited in place."""

    terms: dict[str, GlossaryTerm | None]
    manifest: dict = field(default_factory=dict)
    chapters: dict[int, Chapter] = field(default_factory=dict)
    analysis: dict | None = None
    contexts: dict | None = None
    policies: dict = field(default_factory=dict)
    checkpoints: list[dict] = field(default_factory=list)
    review: dict | None = None
    decisions: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def capture(cls, store: Storage) -> Book:
        """The caller owns the project run lock."""
        with store.state_lock():
            manifest = store.load_manifest()
            chapters = {
                row["index"]: store.load_chapter(row["index"]) for row in manifest["chapters"]
            }
            if len(chapters) != len(manifest["chapters"]) or any(
                ci != chapter.index for ci, chapter in chapters.items()
            ):
                raise ValueError("Invalid chapter inventory")
            return cls(
                {term.source: term for term in store.all_terms()},
                manifest,
                chapters,
                store.load_analysis(),
                store.load_annotation_contexts(),
                {
                    key: store.read_artifact(key)
                    for key in store.list_artifacts("language-policies/")
                    if key.endswith(".json")
                },
                [
                    {key: event[key] for key in ("chapter", "start_index", "count")}
                    for event in store.list_events(event_type="batch_glossary_extracted", limit=0)
                    if all(
                        type(event.get(key)) is int for key in ("chapter", "start_index", "count")
                    )
                ],
            )

    def freeze(self, store: ArtifactStorage) -> dict:
        """Share unchanged chapters and large auxiliary objects across branches and runs."""
        self.require_book()
        return {
            "terms": [asdict(t) for t in self.terms.values() if t is not None],
            "manifest": save_object(store, self.manifest),
            "chapters": [
                save_object(store, c.model_dump(mode="json")) for c in self.chapters.values()
            ],
            "analysis": save_object(store, self.analysis) if self.analysis is not None else None,
            "contexts": save_object(store, self.contexts) if self.contexts is not None else None,
            "policies": save_object(store, self.policies),
            "checkpoints": self.checkpoints,
            "review": save_object(store, self.review) if self.review else None,
            "decisions": self.decisions,
        }

    @classmethod
    def thaw(
        cls,
        store: ArtifactStorage,
        snapshot: dict,
        *,
        terms_only: bool = False,
        known: dict[str, Chapter] | None = None,
    ) -> Book:
        """Read a frozen book. ``known`` collects its chapters by digest, to be shared."""
        terms: dict[str, GlossaryTerm | None] = {
            item["source"]: GlossaryTerm(**item) for item in snapshot["terms"]
        }
        if terms_only or "manifest" not in snapshot:
            return cls(terms)  # Original glossary-only baseline; never borrow live chapters.
        known = {} if known is None else known
        for ref in snapshot["chapters"]:
            if ref not in known:
                known[ref] = Chapter.model_validate(load_object(store, ref))
        chapters = [known[ref] for ref in snapshot["chapters"]]
        return cls(
            terms,
            load_object(store, snapshot["manifest"]),
            {c.index: c for c in chapters},
            load_object(store, snapshot["analysis"]) if snapshot["analysis"] else None,
            load_object(store, snapshot["contexts"]) if snapshot["contexts"] else None,
            load_object(store, snapshot["policies"]),
            snapshot.get("checkpoints", []),
            load_object(store, snapshot["review"]) if snapshot.get("review") else None,
            snapshot.get("decisions", {}),
        )

    def branch(self) -> Book:
        """Copy indexes only. Edits replace term records and detach affected chapters."""
        return replace(
            self,
            terms=self.terms.copy(),
            chapters=self.chapters.copy(),
            decisions=self.decisions.copy(),
        )

    def adopt(self, *others: Book) -> None:
        """Hold the objects of ``others`` where the content is equal.

        What two books share can then be told by identity, without describing it.
        """
        for ci, chapter in self.chapters.items():
            mates = [other.chapters[ci] for other in others if ci in other.chapters]
            same = next((mate for mate in mates if mate == chapter), None)
            if same is None:
                rows = [{s.index: s for s in mate.segments} for mate in mates]
                segments = [
                    next((row[s.index] for row in rows if row.get(s.index) == s), s)
                    for s in chapter.segments
                ]
                same = chapter.model_copy(update={"segments": segments})
            self.chapters[ci] = same

    def require_book(self) -> None:
        if not self.manifest:
            raise ValueError("Glossary-only workspace. Create a new workspace to edit chapters.")

    def titles(self) -> dict[str, dict]:
        rows = {f"chapter:{row['index']}": row for row in self.manifest.get("chapters", [])}
        for entry in self.manifest.get("meta", {}).get("toc_entries", []):
            if entry.get("entry_id"):
                rows[f"toc:{entry['entry_id']}"] = entry
        return rows

    def segments(self) -> Iterator[tuple[int, Segment]]:
        for ci, chapter in self.chapters.items():
            for segment in chapter.segments:
                yield ci, segment

    def cells(self, other: Book | None = None) -> dict[str, object]:
        """Use entire segment images for conflict checks, including protected metadata.

        Revisions share the segments no edit touched. One that ``other`` holds too cannot
        differ from it, so its location is listed without an image.
        """
        shared = {id(segment) for _, segment in other.segments()} if other is not None else set()
        cells = self.facts()
        for ci, segment in self.segments():
            key = segment_id(ci, segment.index)
            if key in cells:
                raise ValueError("Duplicate segment identity")
            cells[key] = None if id(segment) in shared else segment.model_dump(mode="json")
        return cells

    def facts(self) -> dict[str, object]:
        """Describe every location outside the segments, which are few even in a long book."""
        cells: dict[str, object] = {
            f"term:{key}": asdict(t) for key, t in self.terms.items() if t is not None
        }
        for key, row in self.titles().items():
            cells[key] = row.get("title_translated")
        for row in self.manifest.get("chapters", []):
            cells[f"status:{row['index']}"] = row.get("status")
        for field_name in ("book_title_translated", "epub_subjects_translated"):
            cells[f"metadata:{field_name}"] = self.manifest.get("meta", {}).get(field_name)
        return cells

"""Strict request and revision records shared by the editing interfaces."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, model_validator

WORKSPACE_ID = r"^[0-9a-f]{32}$"
EMPTY_PLAN = "This plan has no changes. Add an edit before previewing, saving or committing it."
_Text = Annotated[str, Field(pattern=r"\S")]
_Number = Annotated[int, Field(ge=0)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ResourceEdit(_Record):
    resource: str
    node: _Number
    field: Literal["text", "tail", "href", "src"]
    expected: str
    value: str = Field(min_length=1)


class TocEntry(_Record):
    title: _Text
    resource_href: _Text
    fragment: str = ""
    children: list[TocEntry] = Field(default_factory=list)


class TocInsert(_Record):
    op: Literal["toc.insert"]
    parent_id: _Text | None = None
    index: _Number | None = None
    entry: TocEntry


class TocRemove(_Record):
    op: Literal["toc.remove"]
    entry_id: _Text
    subtree: bool = False


class TocMove(_Record):
    op: Literal["toc.move"]
    entry_id: _Text
    parent_id: _Text | None
    index: _Number | None = None


class TocUpdate(_Record):
    op: Literal["toc.update"]
    entry_id: _Text
    title: _Text | None = None
    resource_href: _Text | None = None
    fragment: str | None = None

    @model_validator(mode="after")
    def check_update(self) -> TocUpdate:
        if self.title is None and self.resource_href is None:
            raise ValueError("Provide a title or a complete destination")
        if self.fragment is not None and self.resource_href is None:
            raise ValueError("A fragment requires resource_href")
        return self


class TocReplace(_Record):
    op: Literal["toc.replace"]
    entries: list[TocEntry] = Field(min_length=1)


TocEdit = TocInsert | TocRemove | TocMove | TocUpdate | TocReplace
SourceOperation = Annotated[TocEdit, Field(discriminator="op")]


def _source_kind(value: object) -> str:
    """The original field-edit wire format has no op discriminator."""
    if isinstance(value, dict):
        return "operation" if "op" in value else "field"
    return "field" if isinstance(value, ResourceEdit) else "operation"


SourceEdit = Annotated[
    Annotated[ResourceEdit, Tag("field")] | Annotated[SourceOperation, Tag("operation")],
    Discriminator(_source_kind),
]


class SourcePlan(_Record):
    version: Literal[1]
    source_sha256: str
    base_revision: _Number
    base_digest: str
    summary: _Text
    allow_body: bool = False
    operations: list[SourceEdit] = Field(min_length=1)

    @model_validator(mode="after")
    def check_operations(self) -> SourcePlan:
        fields = set()
        toc = []
        for edit in self.operations:
            if isinstance(edit, ResourceEdit):
                key = edit.resource, edit.node, edit.field
                if key in fields:
                    raise ValueError("Use one operation per EPUB field")
                fields.add(key)
            elif isinstance(edit, TocEdit):
                toc.append(edit)
        if len(toc) > 1 and any(isinstance(e, TocReplace) for e in toc):
            raise ValueError("toc.replace cannot be combined with other TOC operations")
        return self


class TermEdit(_Record):
    op: Literal["glossary.add", "glossary.update", "glossary.delete"]
    source: _Text
    target: _Text = ""
    reading: str = ""
    type: _Text = "term"
    gender: str = ""
    aliases: list[_Text] = Field(default_factory=list)
    note: str = ""

    @model_validator(mode="after")
    def check_fields(self) -> TermEdit:
        changed = self.model_fields_set - {"op", "source"}
        if self.op == "glossary.add" and "target" not in changed:
            raise ValueError("Adding a term requires a target")
        if self.op == "glossary.update" and not changed:
            raise ValueError("Updating a term requires at least one field")
        if self.op == "glossary.delete" and changed:
            raise ValueError("Deleting a term requires only its source")
        return self


class Placement(_Record):
    """Offsets in the paragraph's joined translation, without object markers."""

    id: _Text
    start: _Number
    end: _Number


class TargetEdit(_Record):
    op: Literal["segment.update", "title.update"]
    id: str
    target: str
    # Known positions of the whole paragraph's items. Without them, objects need their markers.
    placements: list[Placement] | None = None

    @model_validator(mode="after")
    def check_location(self) -> TargetEdit:
        if self.op == "segment.update":
            if not re.fullmatch(r"segment:[0-9]+:[0-9]+", self.id):
                raise ValueError("Expected a segment ID")
        elif not self.id.startswith(("chapter:", "toc:")) or not self.target.strip():
            raise ValueError("Expected a title ID and a non-empty translation")
        elif self.placements is not None:
            raise ValueError("A title has no positioned items")
        return self


class Decision(_Record):
    op: Literal["decision.add"]
    topic: _Text
    decision: _Text
    reason: _Text
    exceptions: list[_Text] = Field(default_factory=list)
    evidence: list[_Text] = Field(default_factory=list)


class Resolution(_Record):
    op: Literal["review.resolve"]
    review_id: _Text
    issue_id: _Text
    decision: Literal["accepted", "dismissed", "deferred"]
    reason: _Text


_Direct = TermEdit | TargetEdit | Decision | Resolution
Edit = Annotated[_Direct, Field(discriminator="op")]


class EditPlan(_Record):
    version: Literal[1]
    workspace: Annotated[str, Field(pattern=WORKSPACE_ID)]
    base_revision: _Number
    summary: _Text
    operations: list[Edit] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_locations(self) -> EditPlan:
        def location(e: _Direct) -> str:
            if isinstance(e, TermEdit):
                return f"term:{e.source}"
            if isinstance(e, Decision):
                return f"decision:{e.topic}"
            if isinstance(e, Resolution):
                return f"review:{e.review_id}:{e.issue_id}"
            return e.id

        keys = {location(e) for e in self.operations}
        if len(keys) != len(self.operations):
            raise ValueError("Use only one operation per location in a batch")
        return self


class Revision(_Record):
    workspace: Annotated[str, Field(pattern=WORKSPACE_ID)]
    revision: _Number
    created_at: str
    summary: _Text
    baseline: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    review_snapshot: str | None = None
    parent: Annotated[str, Field(pattern=WORKSPACE_ID)] | None = None
    parent_revision: _Number | None = None
    restore: _Number | None = None
    operations: list[Edit] = Field(default_factory=list)
    result: str | None = None
    run: str | None = None
    discarded: bool = False

    @model_validator(mode="after")
    def check_kind(self) -> Revision:
        if (self.revision == 0) != (self.baseline is not None):
            raise ValueError("Only revision zero must reference a baseline")
        if (self.parent is None) != (self.parent_revision is None) or (
            self.parent is not None and self.revision
        ):
            raise ValueError("Only revision zero names the revision it was forked from")
        kinds = (
            self.baseline is not None,
            self.restore is not None,
            bool(self.operations),
            self.result is not None,
            self.discarded,
        )
        if sum(kinds) != 1:
            raise ValueError("Invalid workspace revision")
        if self.restore is not None and self.restore >= self.revision:
            raise ValueError("Invalid workspace restore reference")
        return self

    def info(self) -> dict:
        return {
            **self.model_dump(exclude={"operations"}, exclude_none=True),
            "operation_count": len(self.operations),
        }

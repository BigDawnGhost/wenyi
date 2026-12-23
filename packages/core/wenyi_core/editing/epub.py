"""Pinned EPUB views and typed, copy-on-write edits. No workflow or model required."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from difflib import get_close_matches
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Literal

from ..formats.edit.epub import Binding
from ..formats.edit.verification import compare_epub
from ..text.editor import Editor, Edits, Problems
from ..text.units import Unit
from . import models
from .mapping import split_changes
from .source import SourceRevisions


@dataclass(frozen=True)
class Link:
    resource: str
    node: int
    tag: str
    field: str
    raw_href: str
    resource_href: str
    fragment: str
    target_key: str
    external: bool
    label: str | None
    type: str | None


@dataclass(frozen=True)
class Page:
    index: int
    href: str
    anchors: frozenset[str]
    units: tuple[Unit, ...] = field(repr=False)
    incoming: tuple[Link, ...] = field(repr=False)
    outgoing: tuple[Link, ...] = field(repr=False)

    @property
    def headings(self) -> tuple[Unit, ...]:
        return tuple(u for u in self.units if u.role == "title")

    @property
    def title(self) -> str | None:
        return next((u.text.text for u in self.units if u.role == "page-title"), None)


@dataclass(frozen=True)
class NavigationEntry:
    id: str
    title: str
    kind: str
    depth: int
    parent_index: int | None
    destination: str
    fragment: str
    page: Page | None = field(repr=False)


def _navigation(rows: Iterable[dict], spine: Iterable[str]) -> list[dict]:
    """Name directory entries by the fields of ``NavigationEntry``; ``page`` is a path."""
    pages = set(spine)
    return [
        {
            "id": row["entry_id"],
            "title": row["title"],
            "kind": row["kind"],
            "depth": row["depth"],
            "parent_index": row["parent_index"],
            "destination": row["target_key"],
            "fragment": row["fragment"],
            "page": row["resource_href"] if row["resource_href"] in pages else None,
        }
        for row in rows
    ]


@dataclass(frozen=True)
class TocEntry:
    """An explicit new entry. Use a page, an anchored unit or a decoded archive path."""

    title: str
    destination: Page | Unit | str
    fragment: str = ""
    children: tuple[TocEntry, ...] = ()


@dataclass(frozen=True, eq=False)
class Epub:
    """One version of a standalone EPUB. Keep the returned view after each commit."""

    _source: SourceRevisions = field(repr=False)
    revision: int

    @classmethod
    def open(cls, path: str | Path, *, state_dir: str | Path | None = None) -> Epub:
        """Use temporary history unless a folder is supplied for future sessions."""
        source = SourceRevisions(str(Path(path).absolute()), str(state_dir) if state_dir else None)
        return cls(source, len(source.history()) - 1)

    @property
    def source_sha256(self) -> str:
        return self._source.digest

    @cached_property
    def _data(self) -> dict:
        return self._source.inspect(self.revision)

    @property
    def title(self) -> str:
        return self._data["metadata"].get("title", "")

    @property
    def language(self) -> str | None:
        return self._data["metadata"].get("language")

    @property
    def issues(self) -> tuple[dict, ...]:
        return tuple(dict(row) for row in self._data["issues"])

    @property
    def resources(self) -> tuple[str, ...]:
        """Paths of every member that can be edited, starting with the package document (OPF)."""
        return tuple(self._data["resources"])

    def _known(self, resource: str) -> None:
        if resource in self._data["resources"]:
            return
        name = PurePosixPath(resource).name
        similar = [path for path in self.resources if PurePosixPath(path).name == name]
        similar = similar or get_close_matches(resource, self.resources)
        hint = f" Did you mean {' or '.join(map(repr, similar[:3]))}?" if similar else ""
        raise ValueError(
            f"{resource!r} is not an editable resource of this EPUB.{hint} "
            f"Epub.resources lists all {len(self.resources)}"
        )

    @cached_property
    def _editor(self) -> Editor:
        return Editor(binding.unit for binding in self._data["bindings"])

    def editor(self) -> Editor:
        """Keep equal labels at different physical locations independently addressable."""
        return self._editor

    @cached_property
    def links(self) -> tuple[Link, ...]:
        return tuple(Link(**row) for row in self._data["links"])

    @cached_property
    def spine(self) -> tuple[Page, ...]:
        text = defaultdict(list)
        incoming = defaultdict(list)
        outgoing = defaultdict(list)
        for unit in self.editor().units:
            text[unit.group].append(unit)
        for link in self.links:
            outgoing[link.resource].append(link)
            if not link.external:
                incoming[link.resource_href].append(link)
        return tuple(
            Page(
                index,
                href,
                frozenset(self._data["anchors"][href]),
                tuple(text[href]),
                tuple(incoming[href]),
                tuple(outgoing[href]),
            )
            for index, href in enumerate(self._data["spine"])
        )

    @cached_property
    def navigation(self) -> tuple[NavigationEntry, ...]:
        """All declared NAV and NCX entries, including different labels for the same opening."""
        pages = {p.href: p for p in self.spine}
        return tuple(
            NavigationEntry(**{**row, "page": pages.get(row["page"])})
            for row in _navigation(self._data["navigation"], pages)
        )

    @cached_property
    def toc(self) -> tuple[NavigationEntry, ...]:
        """The first nonempty reader directory, in preorder."""
        if not self.navigation:
            return ()
        path = self._data["navigation"][0]["toc_path"]
        return tuple(
            entry
            for entry, row in zip(self.navigation, self._data["navigation"])
            if row["toc_path"] == path
        )

    @cached_property
    def _owners(self) -> dict[tuple[str, int, str], Unit]:
        return {
            (binding.unit.group, *key): binding.unit
            for binding in self._data["bindings"]
            for key, _ in binding.fields
            if key is not None
        }

    def nodes(self, resource: str) -> list[dict]:
        """Detached XML field evidence for a specific member, including text tails."""
        self._known(resource)
        return self._source.inspect(self.revision, resource)["nodes"]

    def edit(self, changes: Edits | None = None, *, allow_body: bool = False) -> EpubEdits:
        """Prepare a batch. Prose and notes stay as published unless ``allow_body`` is set."""
        result = EpubEdits(self, allow_body=allow_body)
        if changes is not None:
            groups = defaultdict(list)
            for change in changes.for_editor(self.editor()):
                if change.side != "source":
                    raise ValueError("Standalone EPUBs have no separate translation side")
                groups[change.index].append(change)
            problems = Problems()
            for index, ranges in groups.items():
                binding: Binding = self._data["bindings"][index]
                with problems.at(index, binding.unit):
                    result._check(binding.unit)
                    for (node, attr), before, value in split_changes(binding.fields, ranges):
                        result.set_field(
                            binding.unit.group, node, attr, expected=before, value=value
                        )
            problems.check()
        return result

    def load_plan(self, data: str | bytes) -> EpubEdits:
        plan = models.SourcePlan.model_validate_json(data)
        if (
            plan.source_sha256 != self.source_sha256
            or plan.base_revision != self.revision
            or plan.base_digest != self._source.fingerprint(self.revision)
        ):
            raise ValueError("EPUB source or revision mismatch")
        return EpubEdits(self, plan)

    def history(self) -> list[dict]:
        return self._source.history()

    def at(self, revision: int) -> Epub:
        if not 0 <= revision < len(self.history()):
            raise ValueError("Unknown EPUB revision")
        return Epub(self._source, revision)

    def restore(self, revision: int) -> Epub:
        record = self._source.restore(revision, self.revision)
        return Epub(self._source, record["revision"])

    def diff(self, previous: Epub | None = None) -> dict:
        if previous is not None and previous._source is not self._source:
            raise ValueError("Compare revisions of the same open book")
        return self._source.diff(previous.revision if previous else 0, self.revision)

    @staticmethod
    def compare(before: str | Path, after: str | Path) -> dict:
        return compare_epub(str(before), str(after))

    def verify(self, against: str | Path | None = None) -> dict:
        return self._source.verify(self.revision, str(against) if against is not None else None)

    def export(self, output: str | Path) -> Path:
        return Path(self._source.export(self.revision, str(output))["output"])

    def handoff(self) -> dict:
        """Return private JSON-ready evidence, not the archive or the revision store."""
        data = self._data
        return {
            "kind": "wenyi.epub",
            "version": 1,
            "source_sha256": self.source_sha256,
            "revision": self.revision,
            "structure": {
                **{k: deepcopy(data[k]) for k in ("opf", "resources", "spine", "issues")},
                "navigation": _navigation(data["navigation"], data["spine"]),
            },
            "units": [
                {
                    "id": u.id,
                    "role": u.role,
                    "text": u.text.text,
                    "objects": [
                        {**(item.data or {}), "hint": item.hint, "note": item.note}
                        for item in u.text.placeholders
                    ],
                    "meta": dict(u.meta),
                }
                for u in self.editor().units
            ],
            "links": deepcopy(data["links"]),
        }


class NavigationEdits:
    def __init__(self, book: Epub):
        self._book = book
        self._edits: list[models.TocEdit] = []

    def _id(self, entry: NavigationEntry) -> str:
        if not any(entry is candidate for candidate in self._book.navigation):
            raise ValueError("Navigation entry belongs to another view")
        return entry.id

    def _destination(self, target: Page | Unit | str, fragment: str) -> tuple[str, str]:
        if isinstance(target, Page):
            if not any(target is page for page in self._book.spine):
                raise ValueError("Page belongs to another view")
            return target.href, fragment
        if isinstance(target, Unit):
            binding = next((b for b in self._book._data["bindings"] if b.unit is target), None)
            if binding is None or not binding.anchor or fragment:
                raise ValueError("Use an anchored unit from this view or specify a page explicitly")
            return target.group, binding.anchor
        return target, fragment

    def _entry(self, entry: TocEntry) -> models.TocEntry:
        href, fragment = self._destination(entry.destination, entry.fragment)
        return models.TocEntry(
            title=entry.title,
            resource_href=href,
            fragment=fragment,
            children=[self._entry(child) for child in entry.children],
        )

    def insert(
        self,
        title: str,
        destination: Page | Unit | str,
        *,
        fragment: str = "",
        parent: NavigationEntry | None = None,
        index: int | None = None,
        children: Iterable[TocEntry] = (),
    ) -> None:
        self._edits.append(
            models.TocInsert(
                op="toc.insert",
                parent_id=self._id(parent) if parent else None,
                index=index,
                entry=self._entry(TocEntry(title, destination, fragment, tuple(children))),
            )
        )

    def update(
        self,
        entry: NavigationEntry,
        *,
        title: str | None = None,
        destination: Page | Unit | str | None = None,
        fragment: str | None = None,
    ) -> None:
        href = None
        if destination is not None:
            href, fragment = self._destination(destination, fragment or "")
        self._edits.append(
            models.TocUpdate(
                op="toc.update",
                entry_id=self._id(entry),
                title=title,
                resource_href=href,
                fragment=fragment,
            )
        )

    def move(
        self, entry: NavigationEntry, *, parent: NavigationEntry | None, index: int | None = None
    ) -> None:
        self._edits.append(
            models.TocMove(
                op="toc.move",
                entry_id=self._id(entry),
                parent_id=self._id(parent) if parent else None,
                index=index,
            )
        )

    def remove(self, entry: NavigationEntry, *, subtree: bool = False) -> None:
        self._edits.append(
            models.TocRemove(op="toc.remove", entry_id=self._id(entry), subtree=subtree)
        )

    def replace(self, entries: Iterable[TocEntry]) -> None:
        self._edits.append(
            models.TocReplace(op="toc.replace", entries=[self._entry(e) for e in entries])
        )


class EpubEdits:
    def __init__(
        self, book: Epub, plan: models.SourcePlan | None = None, *, allow_body: bool = False
    ):
        self._book = book
        self._base = book._source.fingerprint(book.revision)
        self._summary = plan.summary if plan else "Edit EPUB"
        self._allow_body = plan.allow_body if plan else allow_body
        self._operations: list[models.SourceEdit] = []
        self.toc = NavigationEdits(book)
        for operation in plan.operations if plan else ():
            self._add(operation)

    def _check(self, unit: Unit | None) -> None:
        """Text outside every unit, such as pronunciation, is part of the prose too."""
        if not self._allow_body and (unit is None or unit.role in ("body", "note")):
            raise ValueError(
                "Prose and notes are protected. To revise them on purpose, "
                "use edit(..., allow_body=True)"
            )

    def _add(self, edit: models.SourceEdit) -> None:
        if isinstance(edit, models.ResourceEdit):
            self._book._known(edit.resource)
        if isinstance(edit, models.ResourceEdit) and edit.field in ("text", "tail"):
            unit = self._book._owners.get((edit.resource, edit.node, edit.field))
            try:
                self._check(unit)
            except ValueError as error:
                raise ValueError(
                    f"{error} [{edit.resource}, node {edit.node}: {edit.expected!r}]"
                ) from None
        self._operations.append(edit)

    def set_field(
        self,
        resource: str,
        node: int,
        field: Literal["text", "tail", "href", "src"],
        *,
        expected: str,
        value: str,
    ) -> None:
        self._add(
            models.ResourceEdit(
                resource=resource, node=node, field=field, expected=expected, value=value
            )
        )

    def _plan(self, summary: str | None) -> models.SourcePlan:
        operations = [*self._operations, *self.toc._edits]
        if not operations:
            raise ValueError(models.EMPTY_PLAN)
        return models.SourcePlan(
            version=1,
            source_sha256=self._book.source_sha256,
            base_revision=self._book.revision,
            base_digest=self._base,
            summary=self._summary if summary is None else summary,
            allow_body=self._allow_body,
            operations=operations,
        )

    def to_json(self, summary: str | None = None) -> str:
        return self._plan(summary).model_dump_json(exclude_unset=True)

    def preview(self) -> dict:
        result = self._book._source.apply(self._plan(None), dry_run=True)
        for key in result.keys() & {"navigation_before", "navigation"}:
            result[key] = _navigation(result[key], self._book._data["spine"])
        return result

    def commit(self, summary: str | None = None) -> Epub:
        result = self._book._source.apply(self._plan(summary), dry_run=False)
        return Epub(self._book._source, result["revision"])

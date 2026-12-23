"""A Python editing session over an initialized local Wenyi translation."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Literal

from .. import Glossary
from ..config import Config
from ..files.source_hash import source_sha256
from ..storage.workspace import WorkspaceStorage
from ..text.editor import Editor, Edits
from . import execution, models, publication
from .query import differences, title_groups
from .review import Finding, ReviewSnapshot, review_view
from .snapshot import Book
from .units import SavedUnits
from .workspace import Workspaces


@dataclass(frozen=True)
class _Project:
    source: str
    config: Config
    directory: str
    digest: str
    views: dict[tuple[str, int], Book] = field(default_factory=dict, compare=False, repr=False)
    # At most the units last described, for the next revision to take over.
    units: list[SavedUnits] = field(default_factory=list, compare=False, repr=False)

    @classmethod
    def locate(cls, source: str | Path, config: str | Path) -> _Project:
        from ..pipeline.prepare.input_preparation import locate_input_run

        path = str(Path(source).absolute())
        settings = Config.load(str(config))
        settings.state_dir = str(Path(settings.state_dir).absolute())
        directory, digest = locate_input_run(path, settings)
        return cls(path, settings, str(Path(directory).absolute()), digest)

    @contextmanager
    def session(self) -> Iterator[tuple[WorkspaceStorage, Workspaces]]:
        # No connections or locks survive the caller's analysis of a snapshot.
        if source_sha256(self.source) != self.digest:
            raise ValueError("Project source changed; reopen the original input")
        with closing(WorkspaceStorage(self.directory, create=False)) as store:
            yield store, Workspaces(store, self.digest, self.views)


@dataclass(frozen=True, eq=False)
class BookWorkspace:
    """One pinned private revision of a local project, not a standalone SDK Project file."""

    _project: _Project = field(repr=False)
    id: str
    revision: int

    @classmethod
    def create(
        cls, source: str | Path, *, name: str, config: str | Path = "config.yaml"
    ) -> BookWorkspace:
        project = _Project.locate(source, config)
        with project.session() as (_, copies):
            record = copies.create(name)
        return cls(project, record["workspace"], 0)

    @classmethod
    def open(
        cls,
        source: str | Path,
        workspace_id: str,
        *,
        config: str | Path = "config.yaml",
        revision: int | None = None,
    ) -> BookWorkspace:
        project = _Project.locate(source, config)
        with project.session() as (_, copies):
            head = copies.history(workspace_id)[-1]["revision"]
        number = head if revision is None else revision
        if not 0 <= number <= head:
            raise ValueError("Unknown workspace revision")
        return cls(project, workspace_id, number)

    @staticmethod
    def list_workspaces(source: str | Path, *, config: str | Path = "config.yaml") -> list[dict]:
        with _Project.locate(source, config).session() as (_, copies):
            return copies.list_workspaces()

    @staticmethod
    def recover(source: str | Path, *, config: str | Path = "config.yaml") -> dict:
        """Finish an interrupted, previously approved publication; do not start a new one."""
        project = _Project.locate(source, config)
        with closing(WorkspaceStorage(project.directory, create=False)) as store:
            return store.recover(project.digest)

    @cached_property
    def _book(self) -> Book:
        with self._project.session() as (_, copies):
            return copies.view(self.id, self.revision)

    @property
    def glossary(self) -> Glossary:
        """Detached records in insertion order. Use edit().glossary for writes."""
        return Glossary([deepcopy(t) for t in self._book.terms.values() if t is not None])

    @cached_property
    def _content(self) -> SavedUnits:
        content = SavedUnits.from_book(self._book, *self._project.units)
        self._project.units[:] = [content]
        return content

    def editor(self) -> Editor:
        """Use the same editor as for caller-supplied units. Only targets can be committed."""
        return self._content.editor

    @property
    def title_groups(self) -> list[dict]:
        """Exact navigation, chapter, landing and link relationships, not inferred titles."""
        return title_groups(self._book)

    @cached_property
    def review(self) -> ReviewSnapshot | None:
        return review_view(self._book, self._content.segments) if self._book.review else None

    @property
    def decisions(self) -> dict[str, dict]:
        return deepcopy(self._book.decisions)

    def edit(self, changes: Edits | None = None) -> WorkspaceEdits:
        result = WorkspaceEdits(self)
        if changes is not None:
            result._operations.extend(self._content.compile(changes))
        return result

    def load_plan(self, data: str | bytes) -> WorkspaceEdits:
        plan = models.EditPlan.model_validate_json(data)
        if plan.workspace != self.id or plan.base_revision != self.revision:
            raise ValueError("Workspace or revision mismatch")
        return WorkspaceEdits(self, plan)

    def history(self) -> list[dict]:
        with self._project.session() as (_, copies):
            return copies.history(self.id)

    def at(self, revision: int) -> BookWorkspace:
        if not 0 <= revision < len(self.history()):
            raise ValueError("Unknown workspace revision")
        return replace(self, revision=revision)

    def diff(self, previous: BookWorkspace | None = None) -> list[dict]:
        if previous is not None and previous.id != self.id:
            raise ValueError("Compare revisions of the same workspace")
        return differences((previous or self.at(0))._book, self._book)

    def fork(self, name: str) -> BookWorkspace:
        with self._project.session() as (_, copies):
            record = copies.create(name, parent=self.id, revision=self.revision)
        return BookWorkspace(self._project, record["workspace"], 0)

    def restore(self, revision: int) -> BookWorkspace:
        with self._project.session() as (_, copies):
            result = copies.restore(self.id, revision, expected_head=self.revision, dry_run=False)
        return replace(self, revision=result["head"])

    def discard(self) -> BookWorkspace:
        with self._project.session() as (_, copies):
            record = copies.discard(self.id, self.revision)
        return replace(self, revision=record["revision"])

    def handoff(self) -> dict:
        with self._project.session() as (_, copies):
            return copies.handoff(self.id, self.revision)

    def export(
        self, output: str | Path, *, mono: bool = True, bilingual: bool = False
    ) -> tuple[Path, ...]:
        with self._project.session() as (_, copies):
            result = execution.export(
                copies,
                self._project.source,
                self.id,
                self.revision,
                str(output),
                self._project.config,
                mono=mono,
                bilingual=bilingual,
            )
        return tuple(Path(path) for path in result["outputs"])

    def run(
        self,
        stage: Literal["translate", "review"],
        *,
        allow_model: bool = False,
        chapter: int | None = None,
        until_chapter: int | None = None,
        autofix: bool = False,
    ) -> BookWorkspace:
        """Run an explicitly authorized, potentially billable stage in private state."""
        if allow_model is not True or stage not in ("translate", "review"):
            raise ValueError("Choose translate or review and explicitly set allow_model=True")
        from ..llm.factory import build_client
        from ..llm.operations import configured_operations

        config = self._project.config.model_copy(deep=True)
        config.pipeline.review = stage == "review"
        config.pipeline.review_autofix = autofix
        build_client(config).validate_credentials(configured_operations(config, stage))
        with self._project.session() as (store, copies):
            result = execution.run(
                store,
                copies,
                self._project.source,
                self.id,
                self.revision,
                stage,
                config,
                chapter=chapter,
                until_chapter=until_chapter,
                autofix=autofix,
            )
        return replace(self, revision=result["revision"])

    def runs(self) -> list[dict]:
        with self._project.session() as (store, copies):
            return execution.attempts(store, copies, self.id)

    def report(self) -> dict:
        with self._project.session() as (store, copies):
            return execution.report(store, copies, self.id, self.revision)

    def publish(self, *, only: Iterable[str] | None = None, confirm: str | None = None) -> dict:
        """Preview a three-way merge; only an exact, confirmed preview can change the project."""
        selected = tuple(only) if only is not None else ()
        if only is not None and (not selected or isinstance(only, str)):
            raise ValueError("Supply a nonempty collection of locations or omit only")
        with self._project.session() as (store, copies):
            return publication.publish(
                store,
                copies,
                workspace=self.id,
                expected_head=self.revision,
                only=selected,
                confirm=confirm,
            )

    def publications(self) -> list[dict]:
        with self._project.session() as (store, _):
            return publication.publications(store)

    def undo(self, publication_id: str, *, confirm: str | None = None) -> dict:
        with self._project.session() as (store, copies):
            return publication.publish(store, copies, undo=publication_id, confirm=confirm)


class GlossaryEdits:
    def __init__(self, operations: list[models.Edit]):
        self._operations = operations

    def add(self, source: str, target: str, **fields: object) -> None:
        self._operations.append(
            models.TermEdit.model_validate(
                {**fields, "op": "glossary.add", "source": source, "target": target}
            )
        )

    def update(self, source: str, **fields: object) -> None:
        self._operations.append(
            models.TermEdit.model_validate({**fields, "op": "glossary.update", "source": source})
        )

    def delete(self, source: str) -> None:
        self._operations.append(models.TermEdit(op="glossary.delete", source=source))


class WorkspaceEdits:
    def __init__(self, workspace: BookWorkspace, plan: models.EditPlan | None = None):
        self._workspace = workspace
        self._summary = plan.summary if plan else "Edit translation"
        self._operations = list(plan.operations) if plan else []
        self.glossary = GlossaryEdits(self._operations)

    def decide(
        self,
        topic: str,
        decision: str,
        *,
        reason: str,
        exceptions: Iterable[str] = (),
        evidence: Iterable[str] = (),
    ) -> None:
        self._operations.append(
            models.Decision(
                op="decision.add",
                topic=topic,
                decision=decision,
                reason=reason,
                exceptions=list(exceptions),
                evidence=list(evidence),
            )
        )

    def resolve(
        self, issue: Finding, *, decision: Literal["accepted", "dismissed", "deferred"], reason: str
    ) -> None:
        review = self._workspace.review
        if review is None or not any(issue is row for row in review.issues):
            raise ValueError("Finding belongs to another view")
        self._operations.append(
            models.Resolution(
                op="review.resolve",
                review_id=review.id,
                issue_id=issue.issue_id,
                decision=decision,
                reason=reason,
            )
        )

    def _plan(self, summary: str | None) -> models.EditPlan:
        if not self._operations:
            raise ValueError(models.EMPTY_PLAN)
        return models.EditPlan(
            version=1,
            workspace=self._workspace.id,
            base_revision=self._workspace.revision,
            summary=self._summary if summary is None else summary,
            operations=self._operations,
        )

    def to_json(self, summary: str | None = None) -> str:
        return self._plan(summary).model_dump_json(exclude_unset=True)

    def preview(self) -> dict:
        with self._workspace._project.session() as (_, copies):
            return copies.apply(self._plan(None), dry_run=True)

    def commit(self, summary: str | None = None) -> BookWorkspace:
        with self._workspace._project.session() as (_, copies):
            result = copies.apply(self._plan(summary), dry_run=False)
        return replace(self._workspace, revision=result["head"])

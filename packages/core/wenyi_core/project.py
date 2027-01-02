"""Resumable state for a workflow written as ordinary loops, in one SQLite file.

Every step is a layer of results over the source units. A step sees the newest result of the
steps before it, and reading the project shows the top layer. Excluding a unit from a step
therefore needs no bookkeeping: the layer below shows through. Steps are layered in the order
they were first asked for, or as declared when the project is opened.

Results are keyed by the unit's identity and the digest of its source text, and opening a
project with a new document never deletes any. Edited or wrong input cannot destroy paid
work, and text that comes back finds its translation again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, MutableMapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from os import PathLike, fspath
from pathlib import Path
from typing import Any, NamedTuple

from .errors import ProjectFileError, SchemaTooNew
from .files.io_path import require_sqlite_path
from .models.glossary import GlossaryTerm
from .steps.terms import Glossary
from .text.richtext import RichText, from_json, to_json
from .text.tokens import count_tokens, group_by_budget, render_recent_translations
from .text.units import PROSE, Unit, as_translation, following_text

_LOGGER = logging.getLogger(__name__)
_SCHEMA_VERSION = 1
_SCHEMA = """
CREATE TABLE units (
    position INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    digest TEXT NOT NULL,
    id TEXT NOT NULL,
    grp TEXT NOT NULL,
    role TEXT NOT NULL,
    source TEXT NOT NULL,
    meta TEXT NOT NULL
);
CREATE TABLE terms (position INTEGER PRIMARY KEY, source TEXT NOT NULL UNIQUE, term TEXT NOT NULL);
CREATE TABLE data (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE languages (source TEXT NOT NULL, target TEXT NOT NULL);
CREATE TABLE steps (position INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE);
CREATE TABLE results (
    name TEXT NOT NULL,
    digest TEXT NOT NULL,
    step INTEGER NOT NULL REFERENCES steps(position) ON DELETE CASCADE,
    target TEXT NOT NULL,
    PRIMARY KEY (name, digest, step)
);
"""
# The newest result at or below one layer, for the current source text of each unit.
_SELECT = """
SELECT units.*, (
    SELECT target FROM results
    WHERE results.name = units.name AND results.digest = units.digest AND results.step <= :layer
    ORDER BY step DESC LIMIT 1
) AS target FROM units
"""
_TOP = 2**62


class _Row(NamedTuple):
    """Where a unit is stored; its public id is optional and belongs to the caller."""

    position: int
    name: str
    digest: str


@dataclass(frozen=True)
class Batch:
    """Consecutive units of one group that a step has not finished yet."""

    step: str
    units: tuple[Unit, ...]
    _rows: tuple[_Row, ...] = field(repr=False)
    _project: Project = field(repr=False, compare=False)

    def __iter__(self) -> Iterator[Unit]:
        return iter(self.units)

    def __len__(self) -> int:
        return len(self.units)

    @property
    def positions(self) -> tuple[int, ...]:
        """Where these units are in ``project.units()``."""
        return tuple(row.position for row in self._rows)

    @property
    def targets(self) -> list[RichText | None]:
        """Results of the previous steps, which this step may improve."""
        return [unit.target for unit in self.units]

    def saved(self) -> tuple[Unit, ...]:
        """Return the same units with this step's result as ``target``, once it was saved."""
        return self._project._saved(self)

    def current(self) -> tuple[Unit, ...]:
        """Return the units with this step's result once it was saved, and as they are before."""
        return self._project._saved(self, missing_ok=True)

    def terms(self) -> list[GlossaryTerm]:
        """Return the project's terms that occur in this batch."""
        return self._project.glossary.matching(self.units)

    def recent(
        self,
        tokens: int = 600,
        *,
        roles: Collection[str] = PROSE,
        across_groups: bool | None = None,
    ) -> str:
        """Return the latest translations before this batch.

        They come from its own group, unless the project holds a document, where one chapter
        continues the other. ``across_groups`` decides it for both. Read them at call time: a serial loop sees every batch it has just saved. Objects
        appear as ``…`` and units without a translation are skipped.
        """
        if across_groups is None:
            across_groups = self._project._writer is not None
        return self._project._recent(self, tokens, roles, across_groups)

    def following(
        self, *, roles: Collection[str] = PROSE, across_groups: bool | None = None
    ) -> str:
        """Return the next source text after this batch, or an empty string.

        It comes from the batch's own group, unless the project holds a document, where a
        sentence may go on in the next chapter; one that opens with a title begins anew.
        ``across_groups`` decides it, as for ``recent``. Objects appear as ``…``.
        """
        if across_groups is None:
            across_groups = self._project._writer is not None
        return self._project._following(self, roles, across_groups)

    def save(self, targets: Iterable[RichText | str]) -> None:
        """Commit one result per unit atomically and mark this step done for them.

        Results of later steps were based on the previous text, so they are discarded, with
        a logged warning.
        """
        self._project._save(self, list(targets))


class Project:
    """Open or create a project file.

    Pass the freshly extracted units on every run, or none to reopen what is stored. Unit
    metadata and item data must be plain JSON values. Use one file per target language.

    ``steps`` optionally names every step in order. Then a misspelled step is an error, and
    asking how much a late step has left cannot put it before an earlier one. ``languages``
    are remembered as (source, target); opening the file for other languages is an error.
    """

    def __init__(
        self,
        path: str | PathLike[str],
        units: Iterable[Unit] | None = None,
        *,
        steps: Sequence[str] | None = None,
        languages: tuple[str, str] | None = None,
    ) -> None:
        database = Path(require_sqlite_path(fspath(path)))
        if units is None and not database.is_file():
            raise FileNotFoundError(f"No project at {database}; pass the units to create one")
        rows = None if units is None else _unit_rows(units)
        database.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._declared = None if steps is None else tuple(steps)
        self._glossary: Glossary | None = None
        self._writer: Callable[..., None] | None = None
        self._connection = sqlite3.connect(database, isolation_level=None, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        try:
            self._connection.execute("PRAGMA busy_timeout = 5000")
            self._connection.execute("PRAGMA foreign_keys = ON")
            with self._transaction() as db:
                self._initialize(db, database)
                if languages is not None:
                    self._remember_languages(db, database, languages)
                if self._declared is not None:
                    self._declare(db, self._declared)
                if rows is not None:
                    db.execute("DELETE FROM units")
                    db.executemany("INSERT INTO units VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        except BaseException as error:
            self._connection.close()
            if type(error) is sqlite3.DatabaseError:  # Its subclasses report a file in use, say.
                raise ProjectFileError(
                    f"{database} is damaged, or not a Wenyi project: {error}"
                ) from error
            raise

    @staticmethod
    def _initialize(db: sqlite3.Connection, database: Path) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > _SCHEMA_VERSION:
            raise SchemaTooNew(f"{database} was created by a newer version of Wenyi")
        if version == 0:
            if db.execute("SELECT 1 FROM sqlite_master").fetchone():
                raise ProjectFileError(f"{database} is not a Wenyi project")
            for statement in filter(str.strip, _SCHEMA.split(";")):
                db.execute(statement)
            db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")

    @staticmethod
    def _remember_languages(
        db: sqlite3.Connection, database: Path, languages: tuple[str, str]
    ) -> None:
        row = db.execute("SELECT source, target FROM languages").fetchone()
        if row is None:
            db.execute("INSERT INTO languages VALUES (?, ?)", languages)
        elif tuple(row) != languages:
            raise ProjectFileError(
                f"{database} holds a translation from {row['source']} to {row['target']}, not from "
                f"{languages[0]} to {languages[1]}. Use another project file"
            )

    @staticmethod
    def _declare(db: sqlite3.Connection, steps: tuple[str, ...]) -> None:
        known = [row["name"] for row in db.execute("SELECT name FROM steps ORDER BY position")]
        if known != [step for step in steps if step in known]:
            raise ValueError(
                f"This project already has the steps {', '.join(known)} in that order. Keep the "
                "order, or call redo() on the first step that moves"
            )
        if len(known) < len(steps) and known != list(steps[: len(known)]):
            # A step was inserted before one that has results: renumber, keeping all of them.
            offset = db.execute("SELECT MAX(position) FROM steps").fetchone()[0]
            for number, step in enumerate(steps, 1):
                new = offset + number
                old = db.execute("SELECT position FROM steps WHERE name = ?", (step,)).fetchone()
                if old is None:
                    db.execute("INSERT INTO steps VALUES (?, ?)", (new, step))
                    continue
                db.execute("INSERT INTO steps VALUES (?, ?)", (new, f"moving {step}"))
                db.execute("UPDATE results SET step = ? WHERE step = ?", (new, old["position"]))
                db.execute("DELETE FROM steps WHERE position = ?", (old["position"],))
                db.execute("UPDATE steps SET name = ? WHERE position = ?", (step, new))
        db.executemany("INSERT OR IGNORE INTO steps (name) VALUES (?)", [(s,) for s in steps])

    @property
    def glossary(self) -> Glossary:
        """The terms stored in this project. Changes made through it are saved at once."""
        with self._lock:
            if self._glossary is None:
                self._glossary = _StoredGlossary(self)
            return self._glossary

    @property
    def data(self) -> MutableMapping[str, Any]:
        """Your own JSON values, such as a synopsis or a review report.

        Assigning saves at once. Reading returns a copy: after changing a list or dictionary
        you read, assign it again.
        """
        return _StoredData(self)

    def write(
        self,
        destination: str | PathLike[str],
        *,
        bilingual: bool = False,
        source_first: bool = False,
    ) -> None:
        """Write the translated document, finished or not; untranslated text stays as it is.

        This works for a document that ``Engine.open`` has read. For a format of your own, write
        the result of ``units()`` yourself.
        """
        if self._writer is None:
            raise ValueError(
                "This project was not opened from a document. Open it with "
                "engine.open(project_file, document), or write project.units() yourself"
            )
        self._writer(self.units(), destination, bilingual=bilingual, source_first=source_first)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> Project:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def units(self, step: str | None = None) -> list[Unit]:
        """Return every unit in order with its latest translation.

        With ``step``, show the state right after that step, for comparing versions.
        """
        with self._lock:
            layer = _TOP if step is None else self._layer(step)
            if layer is None:
                raise ValueError(f"No results were ever saved for step {step!r}")
            rows = self._connection.execute(_SELECT + "ORDER BY position", {"layer": layer})
            return [_unit(row) for row in rows]

    def pending(
        self,
        step: str,
        *,
        tokens: int = 1800,
        where: Callable[[Unit], bool] | None = None,
    ) -> list[Batch]:
        """Group the units this step has not finished into batches of about ``tokens``.

        ``where`` excludes units from the step; it receives each unit with the previous
        steps' result as ``target``. Asking for a step the first time puts it after all
        steps asked for before, unless the project declares its ``steps``.
        """
        if tokens <= 0:
            raise ValueError("tokens must be positive")
        with self._transaction() as db:
            layer = self._register(db, step)
            rows = db.execute(_SELECT + "ORDER BY position", {"layer": layer - 1}).fetchall()
            done = {
                tuple(row)
                for row in db.execute("SELECT name, digest FROM results WHERE step = ?", (layer,))
            }
        # Runs of consecutive pending units in one group; skipped units do not break a run.
        runs: list[list[tuple[_Row, Unit]]] = [[]]
        for row in rows:
            if (row["name"], row["digest"]) in done:
                runs.append([])  # Neighbors of finished text are not consecutive any more.
                continue
            unit = _unit(row)
            if where is not None and not where(unit):
                continue
            if runs[-1] and unit.group != runs[-1][-1][1].group:
                runs.append([])
            runs[-1].append((_Row(row["position"], row["name"], row["digest"]), unit))
        batches: list[Batch] = []
        for run in runs:
            for group in group_by_budget(
                run, tokens, size=lambda item: count_tokens(item[1].text.text)
            ):
                stored, units = zip(*group, strict=True)
                batches.append(Batch(step, units, stored, self))
        return batches

    def redo(self, step: str, *, where: Callable[[Unit], bool] | None = None) -> int:
        """Discard this step's results, and later steps built on them, so they run again.

        Changing a prompt or a model never discards anything by itself. Return the number of
        units affected. Without ``where``, the step also loses its place in the order.
        """
        with self._transaction() as db:
            layer = self._layer(step)
            if layer is None:
                return 0
            if where is None:
                count = db.execute(
                    "SELECT COUNT(*) FROM results JOIN units USING (name, digest) WHERE step = ?",
                    (layer,),
                ).fetchone()[0]
                db.execute("DELETE FROM steps WHERE position >= ?", (layer,))
                return count
            chosen = [
                (row["name"], row["digest"], layer)
                for row in db.execute(
                    _SELECT + "WHERE (name, digest) IN (SELECT name, digest FROM results WHERE "
                    "step = :layer) ORDER BY position",
                    {"layer": layer},
                ).fetchall()
                if where(_unit(row))
            ]
            db.executemany(
                "DELETE FROM results WHERE name = ? AND digest = ? AND step >= ?", chosen
            )
            return len(chosen)

    def _save(self, batch: Batch, targets: list[Any]) -> None:
        if len(targets) != len(batch.units):
            raise ValueError(f"Expected {len(batch.units)} results, got {len(targets)}")
        encoded = [
            _dumps(to_json(as_translation(target, unit.text)), unit)
            for unit, target in zip(batch.units, targets, strict=True)
        ]
        with self._transaction() as db:
            layer = self._register(db, batch.step)
            discarded = 0
            for row, target in zip(batch._rows, encoded, strict=True):
                key = (row.name, row.digest, layer)
                discarded += db.execute(
                    "DELETE FROM results WHERE name = ? AND digest = ? AND step > ?", key
                ).rowcount
                db.execute("DELETE FROM results WHERE name = ? AND digest = ? AND step = ?", key)
                db.execute(
                    "INSERT INTO results VALUES (?, ?, ?, ?)", (row.name, row.digest, layer, target)
                )

        if discarded:
            _LOGGER.warning(
                "Saving %r discarded %d results of later steps, which have to run again",
                batch.step,
                discarded,
            )

    def _register(self, db: sqlite3.Connection, step: str) -> int:
        """Return the step's layer, giving a new step the next one."""
        if self._declared is not None and step not in self._declared:
            raise ValueError(f"Unknown step {step!r}; this project has {', '.join(self._declared)}")
        if self._declared is not None:
            self._declare(db, self._declared)  # redo() may have removed steps.
        db.execute("INSERT OR IGNORE INTO steps (name) VALUES (?)", (step,))
        return db.execute("SELECT position FROM steps WHERE name = ?", (step,)).fetchone()[0]

    def _saved(self, batch: Batch, *, missing_ok: bool = False) -> tuple[Unit, ...]:
        units = []
        with self._lock:
            layer = self._layer(batch.step)
            for row, unit in zip(batch._rows, batch.units, strict=True):
                found = self._connection.execute(
                    "SELECT target FROM results WHERE name = ? AND digest = ? AND step = ?",
                    (row.name, row.digest, layer),
                ).fetchone()
                if found is None and missing_ok:
                    return batch.units
                if found is None:
                    raise ValueError(f"This batch has no saved {batch.step!r} result yet")
                units.append(replace(unit, target=from_json(json.loads(found["target"]))))
        return tuple(units)

    def _recent(
        self, batch: Batch, tokens: int, roles: Collection[str], across_groups: bool
    ) -> str:
        with self._lock:
            return render_recent_translations(
                (
                    unit.target.render(placeholder=_elided)
                    for unit in self._neighbors(batch, roles, True, across_groups)
                    if unit.target is not None
                ),
                tokens,
            )

    def _following(self, batch: Batch, roles: Collection[str], across_groups: bool) -> str:
        with self._lock:
            return following_text(
                self._neighbors(batch, None, False, across_groups),
                batch.units[0].group,
                roles=roles,
                across_groups=across_groups,
            )

    def _neighbors(
        self, batch: Batch, roles: Collection[str] | None, before: bool, across_groups: bool
    ) -> Iterator[Unit]:
        """Stream units outward from the batch lazily; a window usually needs only a few.

        ``roles`` of ``None`` keeps every unit, for a caller that must see where a part begins.
        """
        layer = self._layer(batch.step)
        rows = self._connection.execute(
            _SELECT
            + "WHERE (:anywhere OR grp = :grp) AND "
            + (
                "position < :at ORDER BY position DESC"
                if before
                else "position > :at ORDER BY position"
            ),
            {
                "layer": _TOP if layer is None else layer,
                "anywhere": across_groups,
                "grp": batch.units[0].group,
                "at": batch._rows[0 if before else -1].position,
            },
        )
        return (_unit(row) for row in rows if roles is None or row["role"] in roles)

    def _layer(self, step: str) -> int | None:
        row = self._connection.execute(
            "SELECT position FROM steps WHERE name = ?", (step,)
        ).fetchone()
        return None if row is None else row[0]

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
                self._connection.execute("COMMIT")
            except BaseException:
                if self._connection.in_transaction:  # SQLite rolls back by itself when full.
                    self._connection.execute("ROLLBACK")
                raise


class _StoredGlossary(Glossary):
    """The one in-memory view of a project's terms, so every user of it sees every change."""

    def __init__(self, project: Project) -> None:
        self._project = project
        with project._lock:
            rows = project._connection.execute("SELECT term FROM terms ORDER BY position")
            terms = [GlossaryTerm(**json.loads(row["term"])) for row in rows]
        self._terms = {term.source: term for term in terms}

    def _write(self, term: GlossaryTerm) -> None:
        with self._project._transaction() as db:
            db.execute(
                "INSERT INTO terms (source, term) VALUES (?, ?) "
                "ON CONFLICT (source) DO UPDATE SET term = excluded.term",
                (term.source, json.dumps(asdict(term), ensure_ascii=False)),
            )
        super()._write(term)

    def remove(self, source: str) -> None:
        with self._project._transaction() as db:
            db.execute("DELETE FROM terms WHERE source = ?", (source,))
        super().remove(source)


class _StoredData(MutableMapping[str, Any]):
    def __init__(self, project: Project) -> None:
        self._project = project

    def __getitem__(self, name: str) -> Any:
        with self._project._lock:
            row = self._project._connection.execute(
                "SELECT value FROM data WHERE name = ?", (name,)
            ).fetchone()
        if row is None:
            raise KeyError(name)
        return json.loads(row["value"])

    def __setitem__(self, name: str, value: Any) -> None:
        encoded = _encode(value, f"Project data {name!r}")
        with self._project._transaction() as db:
            db.execute("INSERT OR REPLACE INTO data VALUES (?, ?)", (name, encoded))

    def __delitem__(self, name: str) -> None:
        with self._project._transaction() as db:
            if not db.execute("DELETE FROM data WHERE name = ?", (name,)).rowcount:
                raise KeyError(name)

    def __iter__(self) -> Iterator[str]:
        with self._project._lock:
            rows = self._project._connection.execute("SELECT name FROM data ORDER BY name")
            return iter([row["name"] for row in rows])

    def __len__(self) -> int:
        with self._project._lock:
            return self._project._connection.execute("SELECT COUNT(*) FROM data").fetchone()[0]


def _elided(_: object) -> str:
    """Objects in context would invite the model to copy them into the current text."""
    return "…"


def _unit(row: sqlite3.Row) -> Unit:
    return Unit(
        from_json(json.loads(row["source"])),
        json.loads(row["meta"]),
        id=row["id"],
        group=row["grp"],
        role=row["role"],
        target=None if row["target"] is None else from_json(json.loads(row["target"])),
    )


def _unit_rows(units: Iterable[Unit]) -> Sequence[tuple[Any, ...]]:
    """Validate the document and name units without an id after their text.

    A content-based name survives insertions and reordering, where a position would shift.
    """
    seen: Counter[str] = Counter()
    explicit: set[str] = set()
    rows = []
    for position, unit in enumerate(units):
        source = _dumps(to_json(unit.text), unit)
        digest = _digest(unit.text)
        if unit.id:
            name = f"id:{unit.id}"
            if unit.id in explicit:
                raise ValueError(f"Duplicate unit id: {unit.id!r}")
            explicit.add(unit.id)
        else:
            name = f"text:{digest[:24]}:{seen[digest]}"
            seen[digest] += 1
        meta = _dumps(unit.meta, unit)
        rows.append((position, name, digest, unit.id, unit.group, unit.role, source, meta))
    return rows


def _digest(text: RichText) -> str:
    """Identify what is translated, with its objects and styles but not the hints about them."""
    content = to_json(text)
    content["placeholders"] = [
        {key: value for key, value in item.items() if key != "hint"}
        for item in content.get("placeholders", ())
    ]
    return hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def _dumps(value: Any, unit: Unit) -> str:
    return _encode(value, f"Unit {unit.id or unit.text.text[:40]!r}: metadata and item data")


def _encode(value: Any, owner: str) -> str:
    """Refuse values JSON would silently change, such as tuples and non-string keys."""
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise TypeError(f"{owner} must be plain JSON values: {error}") from error
    if json.loads(encoded) != value:
        raise TypeError(
            f"{owner} must be plain JSON values "
            "(dict with string keys, list, str, number, bool, None)"
        )
    return encoded

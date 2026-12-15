"""Measure invocation wall time and accumulate completed invocations across resumes."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from types import TracebackType
from typing import Any, Protocol
from uuid import uuid4

from .files.atomic_write import write_text_atomic
from .files.io_path import to_io_path

_observer: ContextVar[Callable[[RunTimer], None] | None] = ContextVar(
    "timing_observer", default=None
)


@contextmanager
def observe_timers(observer: Callable[[RunTimer], None]) -> Iterator[None]:
    """Expose invocation clocks to adapters without changing persisted accounting.

    A nested scope adds its observer; it does not hide the enclosing one.
    """
    outer = _observer.get()
    token = _observer.set(observer if outer is None else _both(outer, observer))
    try:
        yield
    finally:
        _observer.reset(token)


def _both(
    first: Callable[[RunTimer], None], second: Callable[[RunTimer], None]
) -> Callable[[RunTimer], None]:
    def observe(timer: RunTimer) -> None:
        first(timer)
        second(timer)

    return observe


def format_duration(seconds: float) -> str:
    """Format elapsed seconds without wrapping at 24 hours."""
    hours, remainder = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"


def load_timing(run_dir: str) -> dict[str, Any] | None:
    """Read the last committed timing ledger without creating state."""
    try:
        with open(to_io_path(os.path.join(run_dir, "timing.json")), encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None


def save_timing(run_dir: str, record: dict[str, Any]) -> dict[str, Any]:
    """Upsert one invocation atomically; the caller must hold the store's timing lock."""
    ledger = load_timing(run_dir) or {"runs": []}
    runs = {run["id"]: run for run in ledger["runs"]}
    runs[record["id"]] = record
    ledger = {
        "total_seconds": sum(run["elapsed_seconds"] for run in runs.values()),
        "runs": list(runs.values()),
    }
    write_text_atomic(
        os.path.join(run_dir, "timing.json"),
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n",
        mode=0o600,
    )
    return ledger


class TimingStore(Protocol):
    def record_timing(self, record: dict[str, Any]) -> dict[str, Any]:
        """Serialize and persist one invocation's timing."""
        ...


class RunTimer:
    """Time one outer workflow, including waits and I/O, using a monotonic clock."""

    def __init__(self, operation: str, *, clock: Callable[[], float] | None = None) -> None:
        self.operation = operation
        self._clock = clock or time.monotonic
        self._started = self._clock()
        self._stopped: float | None = None
        self._started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self._id = uuid4().hex
        self._status = "running"
        self._finished_at: str | None = None
        # Bind only after the source identity has been validated or initialized.
        self.store: TimingStore | None = None

    @property
    def elapsed(self) -> float:
        end = self._clock() if self._stopped is None else self._stopped
        return max(0.0, end - self._started)

    def __enter__(self) -> RunTimer:
        observer = _observer.get()
        if observer is not None:
            observer(self)
        return self

    def snapshot(self) -> dict[str, Any]:
        """Read the same invocation identity and monotonic time used by the final ledger."""
        return {
            "id": self._id,
            "operation": self.operation,
            "started_at": self._started_at,
            "finished_at": self._finished_at,
            "elapsed_seconds": self.elapsed,
            "status": self._status,
        }

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._stopped = self._clock()
        status = "completed"
        if exc_type is not None:
            status = (
                "interrupted" if issubclass(exc_type, (KeyboardInterrupt, SystemExit)) else "failed"
            )
        self._status = status
        self._finished_at = datetime.now().astimezone().isoformat(timespec="seconds")
        if self.store is not None:
            try:
                self.store.record_timing(self.snapshot())
            except (OSError, ValueError):
                if exc_type is None:
                    raise
                # Preserve the workflow's original exception when persistence also fails.
                logging.getLogger(__name__).warning("Could not save workflow timing.")

"""Pin the semantics of the cross-process file lock shared by the local stores."""

from __future__ import annotations

import errno
import os
import subprocess
import sys
import textwrap
import threading
import time

import pytest
from wenyi_core.storage import locks
from wenyi_core.storage.locks import (
    FileLockHandle,
    LockReentryError,
    StorageBusyError,
    exclusive_file_lock,
)


def test_blocking_acquire_waits_for_release(tmp_path):
    path = tmp_path / ".run.lock"
    holder = FileLockHandle(str(path))
    acquired = threading.Event()
    released = threading.Event()

    def hold_then_release() -> None:
        holder.acquire()
        acquired.set()
        time.sleep(0.3)
        holder.release()
        released.set()

    thread = threading.Thread(target=hold_then_release)
    thread.start()
    try:
        assert acquired.wait(timeout=5)
        started = time.monotonic()
        with exclusive_file_lock(str(path)):
            waited = time.monotonic() - started
    finally:
        thread.join(timeout=5)

    assert released.is_set()
    assert waited >= 0.25, f"expected to wait for the holder, waited {waited:.3f}s"


def test_non_blocking_contention_reports_busy(tmp_path):
    path = tmp_path / ".run.lock"
    holder = FileLockHandle(str(path))
    holder.acquire()
    try:
        started = time.monotonic()
        with pytest.raises(StorageBusyError):
            with exclusive_file_lock(str(path), blocking=False):
                pass
        assert time.monotonic() - started < 1.0
    finally:
        holder.release()


def test_cross_process_exclusion(tmp_path):
    path = tmp_path / ".run.lock"
    program = textwrap.dedent(
        """
        import sys, time
        from wenyi_core.storage.locks import FileLockHandle

        handle = FileLockHandle(sys.argv[1])
        handle.acquire()
        print("locked", flush=True)
        time.sleep(1.0)
        handle.release()
        """
    )
    child = subprocess.Popen(
        [sys.executable, "-c", program, str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        ready = child.stdout.readline().strip()
        assert ready == "locked", child.stderr.read() if child.stderr else ready
        with pytest.raises(StorageBusyError):
            with exclusive_file_lock(str(path), blocking=False):
                pass
    finally:
        child.wait(timeout=30)

    # The child released the lock on exit, so the blocking acquisition succeeds.
    with exclusive_file_lock(str(path)):
        pass


def test_exception_inside_context_releases(tmp_path):
    path = tmp_path / ".run.lock"
    with pytest.raises(RuntimeError):
        with exclusive_file_lock(str(path)):
            raise RuntimeError("boom")

    with exclusive_file_lock(str(path), blocking=False):
        pass


@pytest.mark.skipif(os.name == "nt", reason="POSIX signal delivery")
def test_blocking_acquire_can_be_interrupted(tmp_path):
    path = tmp_path / ".run.lock"
    program = textwrap.dedent(
        """
        import os, signal, sys, threading, time
        from wenyi_core.storage.locks import exclusive_file_lock

        def interrupt():
            time.sleep(0.1)
            os.kill(os.getpid(), signal.SIGINT)

        threading.Thread(target=interrupt, daemon=True).start()
        try:
            with exclusive_file_lock(sys.argv[1], timeout_ms=10000):
                raise AssertionError("Entered a lock held by the parent")
        except KeyboardInterrupt:
            print("interrupted", flush=True)
        """
    )
    with exclusive_file_lock(str(path)):
        result = subprocess.run(
            [sys.executable, "-c", program, str(path)],
            capture_output=True,
            text=True,
            timeout=3,
        )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "interrupted"


def test_interrupt_after_acquisition_releases_the_lock(tmp_path, monkeypatch):
    path = str(tmp_path / ".run.lock")

    def interrupt(_: str) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        # The holder record is written once the OS lock is already owned.
        patch.setattr(locks, "_write_holder_record", interrupt)
        with pytest.raises(KeyboardInterrupt):
            with exclusive_file_lock(path):
                pytest.fail("Interrupted acquisition entered the context")
    with exclusive_file_lock(path, blocking=False):
        pass


def test_same_thread_reentry_is_detected_without_waiting(tmp_path):
    path = str(tmp_path / ".run.lock")
    with exclusive_file_lock(path):
        started = time.monotonic()
        with pytest.raises(LockReentryError):
            with exclusive_file_lock(path, timeout_ms=100):
                pytest.fail("Re-entering the owning thread's lock must not enter")
        assert time.monotonic() - started < 2
    with exclusive_file_lock(path, blocking=False):
        pass


def test_release_keeps_reentry_detection_for_the_next_owner(tmp_path, monkeypatch):
    """A thread that takes over during a release must keep its own ownership record."""
    path = str(tmp_path / ".run.lock")
    first, second = FileLockHandle(path), FileLockHandle(path)
    releasing, attempted, released = threading.Event(), threading.Event(), threading.Event()
    forget = locks._forget_held_lock
    outcome = []

    def forget_after_takeover_attempt(lock_path: str) -> None:
        releasing.set()
        attempted.wait(timeout=5)
        forget(lock_path)

    def take_over() -> None:
        releasing.wait(timeout=5)
        try:
            second.acquire(blocking=False)
        except StorageBusyError:
            attempted.set()
            second.acquire(timeout_ms=5000)
        attempted.set()
        released.wait(timeout=5)
        try:
            FileLockHandle(path).acquire(blocking=False)
        except StorageBusyError as error:
            outcome.append(type(error))
        finally:
            second.release()

    monkeypatch.setattr(locks, "_forget_held_lock", forget_after_takeover_attempt)
    first.acquire()
    thread = threading.Thread(target=take_over)
    thread.start()
    first.release()
    released.set()
    thread.join(timeout=10)

    assert outcome == [LockReentryError]


def test_blocking_wait_reports_holder_and_duration(tmp_path, capsys):
    path = tmp_path / ".run.lock"
    holder = FileLockHandle(str(path))
    acquired = threading.Event()
    released = threading.Event()

    def hold_then_release() -> None:
        holder.acquire()
        acquired.set()
        time.sleep(0.3)
        holder.release()
        released.set()

    thread = threading.Thread(target=hold_then_release)
    thread.start()
    try:
        assert acquired.wait(timeout=5)
        with exclusive_file_lock(str(path)):
            pass
    finally:
        thread.join(timeout=5)

    assert released.is_set()
    captured = capsys.readouterr()
    assert f"Waiting for lock {path}" in captured.err
    assert f"pid={os.getpid()}" in captured.err
    assert "waited" in captured.err


@pytest.mark.parametrize("as_bytes", [False, True], ids=["str", "bytes"])
def test_bytes_lock_path_matches_the_text_path(tmp_path, as_bytes):
    path = str(tmp_path / ".run.lock")
    lock_path = os.fsencode(path) if as_bytes else path
    with exclusive_file_lock(lock_path, blocking=False):
        with pytest.raises(StorageBusyError):
            with exclusive_file_lock(path, blocking=False):
                pytest.fail("the text path should contend with the bytes path")


def test_non_contention_os_error_is_not_reported_as_busy(tmp_path):
    # A missing parent directory refuses the open outright. Calling that "busy"
    # hides a real failure behind a message about a workflow that never started.
    missing = tmp_path / "missing" / ".run.lock"
    with pytest.raises(OSError) as raised:
        with exclusive_file_lock(str(missing), blocking=False):
            pytest.fail("acquired a lock inside a directory that does not exist")
    assert not isinstance(raised.value, StorageBusyError)


@pytest.mark.parametrize(
    "blocking, expected",
    [
        (False, False),
        (True, True),
    ],
    ids=["non-blocking", "blocking"],
)
def test_contention_errnos_are_classified_the_same_for_both_modes(blocking, expected):
    for number in (errno.EACCES, errno.EAGAIN, errno.EDEADLK, errno.EWOULDBLOCK):
        assert locks._is_contention(OSError(number, "contended")) is True
        assert locks._still_waiting(OSError(number, "contended"), blocking, None) is expected


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.ENOENT, errno.EPERM, errno.EROFS])
def test_other_errnos_are_failures_rather_than_contention(number):
    error = OSError(number, "not contention")
    assert locks._is_contention(error) is False
    assert locks._still_waiting(error, True, None) is False


def test_same_path_reentry_contends_instead_of_being_detected(tmp_path):
    """Pin the pass-through ruling: the primitive never inspects process-local state."""
    path = str(tmp_path / ".run.lock")
    entered = threading.Event()
    outcome = []

    def contender() -> None:
        try:
            with exclusive_file_lock(path, timeout_ms=200):
                entered.set()
        except StorageBusyError:
            outcome.append("busy")

    with exclusive_file_lock(path):
        thread = threading.Thread(target=contender)
        thread.start()
        thread.join(timeout=5)
    assert not entered.is_set(), "a second handle must contend, not reuse the outer lock"
    assert outcome == ["busy"], "re-entry must look like any other contender"
    with exclusive_file_lock(path, blocking=False):
        pass

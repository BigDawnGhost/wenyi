"""Run independent model requests at once without giving up a deterministic order."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TypeVar

ItemT = TypeVar("ItemT")
ResultT = TypeVar("ResultT")


def parallel(
    function: Callable[[ItemT], ResultT], items: Iterable[ItemT], *, max_workers: int = 4
) -> Iterator[tuple[ItemT, ResultT]]:
    """Yield ``(item, result)`` in input order while up to ``max_workers`` calls run.

    Save each result inside your own loop: that keeps all writes in one thread and in order.
    When a call fails, no further calls are started, the results of those already started are
    still delivered, and then the first error is raised. Calls run at most a few items ahead
    of your loop, so little paid work is ever waiting to be saved.
    """
    if max_workers < 1:
        raise ValueError("max_workers must be at least 1")
    upcoming = iter(items)
    running: deque[tuple[ItemT, Future[ResultT]]] = deque()
    error: BaseException | None = None
    with ThreadPoolExecutor(max_workers) as pool:

        def start(count: int) -> None:
            for _, item in zip(range(count), upcoming):
                running.append((item, pool.submit(function, item)))

        try:
            start(max_workers * 2)
            while running:
                item, future = running.popleft()
                failure = future.exception()  # Also budget stops, which are not Exceptions.
                if failure is not None:
                    error = error or failure
                    running = deque((i, f) for i, f in running if not f.cancel())
                    continue
                if error is None:
                    start(1)
                yield item, future.result()
        finally:
            for _, future in running:
                future.cancel()
    if error is not None:
        raise error
